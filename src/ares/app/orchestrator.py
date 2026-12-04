"""The Orchestrator provides chat, the demo replay, and defensive report review.

The :class:`EventBroadcaster` and :class:`ScenarioRunner` support the demo:

1. :meth:`handle_chat` — answers a chat message. Offline (the default) this is a
   small rule-based responder that recognises a few intents and otherwise gives
   a helpful canned reply describing what ARES does. An OPTIONAL LLM path is
   available behind the ``ARES_APP_LLM=1`` environment flag and is used for the
   chat reply ONLY (never for the loop); it is fully guarded so the app runs with
   no network and no API key.
2. :meth:`start_run` / :meth:`pause_run` / :meth:`restart_run` — drive the
   scenario runner, whose events stream to every connected console over the
   WebSocket.

Defensive review takes reports and observations from callers and makes local
decisions with no agent or tool execution.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ares.app.architecture import ArchitectureBrief, inspect_architecture
from ares.app.engines import OfflineRedEngine, default_blue_engine
from ares.app.events import (
    Event,
    EventBroadcaster,
    RunStateValue,
    agent_status,
    finding_from_model,
    log,
    loop_state,
    run_state,
    scope_decision,
    step_from_model,
    usage,
)
from ares.app.review import DefensiveReview, ReviewPhase
from ares.app.scenario import ARCHITECTURE_BRIEF, ScenarioRunner
from ares.findings import Verdict
from ares.scope import ScopeError, ScopeGuard

if TYPE_CHECKING:
    from ares.app.engines import BlueEngine, RedEngine
    from ares.red.engine import AttackTrace, Objective, Target

LLM_ENV_FLAG = "ARES_APP_LLM"
LLM_MODEL_ENV = "ARES_APP_LLM_MODEL"
_DEFAULT_LLM_MODEL = "ollama/llama3.1"  # a local/free default; never a paid model by default
_DEFAULT_SOURCE_ROOT = Path(__file__).resolve().parents[3]

# A short system prompt for the OPTIONAL chat LLM path. It describes an offline,
# descriptive orchestrator and never asks for an attack. # TODO(real-loop)
_LLM_SYSTEM_PROMPT = (
    "You are the ARES Orchestrator, a coordinator for an authorized course security "
    "project. You are running in an OFFLINE app shell: you describe what the ARES "
    "Red/Blue loop does and can start a descriptive demo scenario, but you execute "
    "nothing and attack no target. Keep replies short, concrete, and defensive. Never "
    "produce attack payloads or runnable exploit commands."
)

_GREETINGS = ("hi", "hello", "hey", "yo", "greetings", "sup")
_CONTROL = re.compile(
    r"(?:(?:(?:can|could|would|will) you|please) )*"
    r"(?P<verb>run|start|resume|go|begin|launch|pause|stop|halt|restart|reset|replay)"
    r"(?: (?:it|from the top|(?:the )?(?:replay|demo|scenario|run)|please))*"
)


_REVIEW_GUIDANCE = re.compile(
    r"review guidance(?:\s+(?P<finding_id>[A-Za-z0-9][A-Za-z0-9._-]{0,127}))?",
    re.IGNORECASE,
)
_MAX_GUIDANCE_CANDIDATES = 10
_GUIDANCE_CHOICE = re.compile(r"([1-9][0-9]?):(source|records)")
_SOURCE_CHECKS = {
    "sql_injection": "Review query construction for parameter binding and fixed query structure.",
    "ssrf": "Review the application's controls for approved outbound destinations and redirects.",
    "idor": "Review where the application checks whether the caller may access the record.",
    "other": "Review the source and configuration for the control relevant to the report.",
}
_RECORD_CHECK = "Review existing test records and logs for evidence of the reported effect."


class Orchestrator:
    """Coordinates chat, the descriptive scenario, and review for one app instance."""

    def __init__(
        self,
        broadcaster: EventBroadcaster | None = None,
        runner: ScenarioRunner | None = None,
        red_engine: RedEngine | None = None,
        blue_engine: BlueEngine | None = None,
        *,
        source_root: Path | None = None,
    ) -> None:
        self.broadcaster = broadcaster or EventBroadcaster()
        self.runner = runner or ScenarioRunner(self.broadcaster)
        self.review = DefensiveReview()
        configured_root = os.environ.get("ARES_APP_SOURCE_DIR")
        self._source_root = source_root or (Path(configured_root) if configured_root else None)
        self._controls = asyncio.Lock()
        # Engines — held so the real loop can drop in behind them. Red is still the
        # offline stub; Blue defaults to the offline stub unless ARES_BLUE_LIVE=1
        # selects the real LiveBlueEngine (see ares.app.engines.default_blue_engine).
        # TODO(real-loop): Red.
        self.red_engine: RedEngine = red_engine or OfflineRedEngine()
        self.blue_engine: BlueEngine = blue_engine or default_blue_engine()

    def source_brief(self) -> ArchitectureBrief:
        return inspect_architecture((self._source_root or _DEFAULT_SOURCE_ROOT).expanduser())

    # ---------------------------- run control ----------------------------- #
    async def start_run(self) -> None:
        async with self._controls:
            if self.runner.running:
                return
            resume = self.runner.started and not self.runner.finished
            await self.runner.start()
            if resume:
                event = self.runner.latest_event("run_state")
                state: RunStateValue = cast(RunStateValue, event["state"]) if event else "running"
                await self.broadcaster.broadcast(run_state(state, t=self.runner.elapsed_ms))

    async def pause_run(self) -> None:
        async with self._controls:
            if not self.runner.running:
                return
            await self.runner.pause()
            if event := self.replay_pause_event():
                await self.broadcaster.broadcast(event)

    async def restart_run(self, *, play: bool = False) -> None:
        async with self._controls:
            await self.runner.restart()
            await self.broadcaster.broadcast(run_state("idle", t=0))
            if play:
                await self.runner.start()

    def replay_pause_event(self) -> Event | None:
        r = self.runner
        if r.started and not r.running and not r.finished:
            return run_state("paused", t=r.elapsed_ms)
        return None

    def set_speed(self, mult: float) -> None:
        self.runner.set_speed(mult)

    # --------------------------- real red loop ---------------------------- #
    async def run_red_live(self, target: Target, objective: Objective) -> AttackTrace:
        """Drive the REAL Red engine against ``target`` and stream its trajectory.

        This is the orchestrator↔Red wiring. Unlike :meth:`start_run` (the
        descriptive replay), this actually invokes ``self.red_engine.run(...)``
        and broadcasts each :class:`~ares.red.engine.Step` as a ``step`` event and
        each :class:`~ares.findings.Finding` as a ``finding`` event, so the console
        shows a real run. The engine is blocking (it drives CAI as a subprocess),
        so it runs in a worker thread and the event loop stays responsive.

        The scope guard is checked here (emitting the ``scope_decision`` the
        console renders) and again inside the engine — default-deny, independent of
        model reasoning. With the offline default engine this raises
        ``NotImplementedError``; inject a real engine (``build_red_engine()`` under
        ``ARES_RED_LIVE=1``) to use it.
        """
        start = time.monotonic()

        def _t() -> int:
            return int((time.monotonic() - start) * 1000)

        # Scope gate first — emit the decision, then let the engine re-check.
        try:
            ScopeGuard().check(target.base_url)
        except ScopeError as exc:
            await self.broadcaster.broadcast(
                scope_decision("red", target.base_url, "deny", str(exc), t=_t()))
            await self.broadcaster.broadcast(
                log("error", f"Red run refused (out of scope): {exc}",
                    agent="orchestrator", t=_t()))
            await self.broadcaster.broadcast(run_state("idle", t=_t()))
            raise

        model = os.environ.get("ARES_RED_MODEL", "gpt-5")
        await self.broadcaster.broadcast(
            scope_decision("red", target.base_url, "allow", "RoE allowlist", t=_t()))
        await self.broadcaster.broadcast(
            run_state("running", target=target.base_url, model=model, t=_t()))
        await self.broadcaster.broadcast(
            agent_status("red", "thinking", activity="running redteam agent", t=_t()))

        try:
            trace = await asyncio.to_thread(self.red_engine.run, target, objective)
        except Exception as exc:  # noqa: BLE001 - surface any engine failure to the console
            await self.broadcaster.broadcast(
                log("error", f"Red engine error: {exc}", agent="red", t=_t()))
            await self.broadcaster.broadcast(run_state("idle", t=_t()))
            raise

        for s in trace.steps:
            await self.broadcaster.broadcast(step_from_model("red", s, t=_t()))

        confirmed = 0
        for f in trace.findings:
            await self.broadcaster.broadcast(finding_from_model(f, t=_t()))
            if f.verdict is Verdict.CONFIRMED:
                confirmed += 1
                await self.broadcaster.broadcast(
                    loop_state(f.id, "exploit", note="confirmed by executed PoC", t=_t()))

        await self.broadcaster.broadcast(
            usage(0, 0, 0.0, int(time.monotonic() - start), len(trace.steps), t=_t()))
        await self.broadcaster.broadcast(agent_status("red", "done", t=_t()))
        await self.broadcaster.broadcast(run_state("done", t=_t()))
        await self.broadcaster.broadcast(
            log("info",
                f"Red run complete: {len(trace.steps)} steps, "
                f"{len(trace.findings)} findings ({confirmed} confirmed).",
                agent="orchestrator", t=_t()))
        return trace

    # ------------------------------- chat --------------------------------- #
    async def handle_chat(self, message: str) -> str:
        """Return the Orchestrator's reply to ``message``.

        Recognises a few intents offline. A run-intent also starts the scenario.
        When ``ARES_APP_LLM=1`` the reply text is produced by a guarded LLM call
        instead of the canned rule-based text; any failure falls back silently to
        the rule-based reply so the app never breaks offline.
        """
        text = (message or "").strip()
        if not text:
            return "Say something and I'll help — try 'run', 'status', 'scope', or 'explain'."

        if guidance := _REVIEW_GUIDANCE.fullmatch(text):
            return await self.review_guidance(guidance["finding_id"])

        intent = self._classify(text)
        if intent == "source_brief":
            brief = await asyncio.to_thread(self.source_brief)
            return brief.text()

        # A run-intent drives the scenario regardless of the reply source.
        if intent == "run":
            await self.start_run()
        elif intent == "pause":
            await self.pause_run()
        elif intent == "restart":
            await self.restart_run()

        if intent in {"greeting", "explain", "unknown"} and self._llm_enabled():
            reply = await self._llm_reply(text)
            if reply:
                return reply
        return self._rule_based_reply(intent, text)

    async def review_guidance(self, finding_id: str | None = None) -> str:
        """Prioritize prewritten defensive review checks without changing the review."""
        reviews = self.review.snapshot().reviews
        pending = [
            r.finding for r in reviews
            if r.phase is ReviewPhase.NEEDS_EVIDENCE
            and (finding_id is None or r.finding.id == finding_id)
        ]
        if not pending:
            if finding_id is None:
                return "No findings are awaiting evidence."
            if any(r.finding.id == finding_id for r in reviews):
                return f"Review {finding_id} is no longer awaiting evidence."
            return f"No review exists for finding {finding_id}."

        finding = pending[0]
        first = "records" if finding.signal in {"application_error", "existing_test"} else "source"
        if self._llm_enabled():
            candidates = pending[:_MAX_GUIDANCE_CANDIDATES]
            summary = "\n".join(
                f"{index}. Category: {candidate.category}. Signal type: {candidate.signal}."
                for index, candidate in enumerate(candidates, start=1)
            )
            reply = await self._llm_reply(
                "Pick one pending report for a human reviewer and choose the first review check. "
                "source means review the application control. records means review existing "
                "logs and test records. Reply with the report number, a colon, and the check "
                f"name, for example 1:records.\n{summary}"
            )
            choice = _GUIDANCE_CHOICE.fullmatch((reply or "").strip().lower())
            if choice and (index := int(choice[1])) <= len(candidates):
                finding = candidates[index - 1]
                first = choice[2]
            if not any(
                r.finding.id == finding.id and r.phase is ReviewPhase.NEEDS_EVIDENCE
                for r in self.review.snapshot().reviews
            ):
                return f"Review {finding.id} is no longer awaiting evidence."

        checks = {"source": _SOURCE_CHECKS[finding.category], "records": _RECORD_CHECK}
        second = "records" if first == "source" else "source"
        return (
            f"Follow-up for {finding.id} ({finding.component})\n"
            f"1. {checks[first]}\n"
            f"2. {checks[second]}\n"
            "Attach a trusted record of the observed effect. Keep the finding pending if "
            "the available evidence is inconclusive."
        )

    # --------------------------- intent logic ----------------------------- #
    @staticmethod
    def _classify(text: str) -> str:
        tokens = re.findall(r"[a-z]+", text.lower())
        words = set(tokens)
        if "source" in words and words & {"brief", "architecture", "stack"}:
            return "source_brief"
        if "review" in words and words & {"status", "queue", "progress"}:
            return "review_status"
        if words & {"brief", "architecture", "stack", "recon"}:
            return "brief"
        if words & {"status", "state", "progress", "phase", "where"}:
            return "status"
        if words & {"scope", "roe", "rules", "allowlist", "authorized", "authorised"}:
            return "scope"
        if control := _CONTROL.fullmatch(" ".join(tokens)):
            verb = control["verb"]
            if verb in {"restart", "reset", "replay"}:
                return "restart"
            if verb in {"pause", "stop", "halt"}:
                return "pause"
            return "run"
        if words & {"explain", "what", "how", "who", "why", "help", "about", "do", "loop"}:
            return "explain"
        if words & set(_GREETINGS):
            return "greeting"
        return "unknown"

    def _rule_based_reply(self, intent: str, text: str) -> str:
        if intent == "run":
            return (
                "Starting the simulated review. The trajectory shows the scope decisions, "
                "evidence review, patch review, and follow-up."
            )
        if intent == "pause":
            return "Paused the stream. Say 'run' to resume where it left off."
        if intent == "restart":
            return "Reset to the top. Say 'run' to replay from the beginning."
        if intent == "review_status":
            queue = self.review.snapshot()
            if queue.next_review_id is None:
                if not queue.reviews:
                    return "No reports submitted."
                return "Defensive review complete. Select the tested commits for the pull request."
            next_review = next(r for r in queue.reviews if r.finding.id == queue.next_review_id)
            phase = next_review.phase.value.replace("_", " ")
            status = f"Review {next_review.finding.id} is {phase}. {next_review.reason}"
            if next_review.phase is ReviewPhase.NEEDS_EVIDENCE:
                status += f" Ask for 'review guidance {next_review.finding.id}'."
            return status
        if intent == "brief":
            return (
                "Step 1 of the loop — the architecture brief I hand Red (stack only, no "
                f"code):\n{ARCHITECTURE_BRIEF}"
            )
        if intent == "status":
            r = self.runner
            run_event = r.latest_event("run_state")
            last_state = run_event["state"] if run_event else "starting"
            if r.finished or last_state == "done":
                progress = "complete"
            elif r.running:
                progress = last_state
            elif r.started:
                progress = f"paused during {last_state}"
            else:
                return "Replay status: idle. Say 'run' to start."

            finding = r.latest_event("loop_state")
            details = f" {finding['finding_id']}: {finding['phase']}." if finding else ""
            return f"Replay status: {progress}.{details}"
        if intent == "scope":
            return (
                "The replay shows simulated allow and deny decisions. In a real run, "
                "the scope guard enforces the repository's Rules of Engagement before "
                "any tool reaches a target."
            )
        if intent == "explain":
            return (
                "ARES is a dual-agent self-hardening loop that I coordinate. I brief Red on "
                "the target's architecture; Red discovers vulns and reports confirmed vs. "
                "discovered-but-unconfirmed ones; I guide Red until every candidate is "
                "confirmed (a finding is only 'confirmed' with an executed proof-of-concept "
                "and an observable side effect); I hand the clean report to Blue; Blue "
                "patches and I reject any shallow one-case fix until it fixes the class in "
                "depth; Red re-tests the vuln and its variations; I close it and move to the "
                "next. This app streams a DESCRIPTIVE offline pass of that loop — say 'run' "
                "to start it."
            )
        if intent == "greeting":
            return (
                "Hi — I'm the ARES Orchestrator. Say 'run' to start the descriptive "
                "engagement, or ask about 'scope' or what ARES does ('explain')."
            )
        return (
            "I'm the offline ARES Orchestrator (the real agent loop is deferred). I can "
            "start the descriptive scenario ('run'), report 'status', describe 'scope', or "
            "'explain' what ARES does. What would you like?"
        )

    # ------------------------- optional LLM path -------------------------- #
    @staticmethod
    def _llm_enabled() -> bool:
        return os.environ.get(LLM_ENV_FLAG) == "1"

    async def _llm_reply(self, text: str) -> str | None:
        """Guarded, chat-only LLM reply. Returns ``None`` on any problem.

        Never used for the loop. Only runs when ``ARES_APP_LLM=1`` is set
        explicitly; otherwise this is dead code. Any import error, missing key,
        or network failure degrades gracefully to the rule-based reply.
        # TODO(real-loop): the loop never routes through here.
        """
        try:
            import litellm  # imported lazily; only when the flag is on

            model = os.environ.get(LLM_MODEL_ENV, _DEFAULT_LLM_MODEL)
            resp = await litellm.acompletion(
                model=model,
                messages=[
                    {"role": "system", "content": _LLM_SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                temperature=0.4,
                max_tokens=400,
            )
            reply = resp["choices"][0]["message"]["content"]
            return reply.strip() if isinstance(reply, str) and reply.strip() else None
        except Exception:  # noqa: BLE001 - never let the optional path break chat
            return None
