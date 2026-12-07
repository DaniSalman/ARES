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
import concurrent.futures
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast

from ares.app.architecture import ArchitectureBrief, inspect_architecture
from ares.app.engines import (
    BLUE_LIVE_ENV_FLAG,
    OfflineBlueEngine,
    OfflineRedEngine,
    default_blue_engine,
)
from ares.app.events import (
    Event,
    EventBroadcaster,
    RunStateValue,
    agent_status,
    finding_from_model,
    handoff,
    log,
    loop_state,
    run_state,
    scope_decision,
    step,
    usage,
)
from ares.app.live import LiveRunManager
from ares.app.review import DefensiveReview, ReviewPhase
from ares.app.scenario import ARCHITECTURE_BRIEF, ScenarioRunner
from ares.findings import Finding, Verdict
from ares.scope import ScopeError, ScopeGuard

if TYPE_CHECKING:
    from ares.app.engines import BlueEngine, RedEngine
    from ares.red.engine import AttackTrace, Objective, Step, Target

LLM_ENV_FLAG = "ARES_APP_LLM"
LLM_MODEL_ENV = "ARES_APP_LLM_MODEL"
_DEFAULT_LLM_MODEL = "ollama/llama3.1"  # a local/free default; never a paid model by default
_DEFAULT_SOURCE_ROOT = Path(__file__).resolve().parents[3]
BLUE_SOURCE_ENV = "ARES_BLUE_SOURCE_DIR"

# Streamed text is clipped (the console is a live view; a tool output can be megabytes).
# The wire carries a marker, never silently dropped text.
_CLIP_THOUGHT = 1500
_CLIP_ACTION = 1500
_CLIP_OBSERVATION = 4000
_CLIP_DIFF = 20000


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}\n[truncated {len(text) - limit} chars]"


def _blue_usage(engine: object) -> tuple[int, int, float]:
    """Blue's metered (tokens_in, tokens_out, cost_usd) so far, ``0`` if it has no meter."""
    meter = getattr(engine, "meter", None)
    return (
        int(getattr(meter, "tokens_in", 0) or 0),
        int(getattr(meter, "tokens_out", 0) or 0),
        float(getattr(meter, "spent_usd", 0.0) or 0.0),
    )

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
        # A misconfigured live Blue (ARES_BLUE_LIVE=1 but no source dir / model / cap) must
        # not stop the console from starting: it is recorded, reported in /api/health and as
        # a warning when a run would have handed off, and Blue stays offline.
        self._blue_config_error: str | None = None
        if blue_engine is None:
            try:
                blue_engine = default_blue_engine()
            except (ValueError, ImportError, OSError) as exc:
                self._blue_config_error = f"live Blue is misconfigured: {exc}"
                blue_engine = OfflineBlueEngine()
        self.blue_engine: BlueEngine = blue_engine
        # Blue's own spend cap as configured (captured once): each live run's budget is
        # derived from it, never from a cap a previous run lowered.
        self._blue_base_cap: float | None = None
        self._blue_base_known = False
        self.red_engine_injected = red_engine is not None
        # monotonic time of the last streamed step (the live-run heartbeat reads it)
        self.last_step_at = time.monotonic()
        # The console's live Red run (ARES_RED_LIVE=1); owns the one-at-a-time lock.
        self.live = LiveRunManager(self)

    def source_brief(self) -> ArchitectureBrief:
        return inspect_architecture((self._source_root or _DEFAULT_SOURCE_ROOT).expanduser())

    # ---------------------------- run control ----------------------------- #
    async def start_run(self) -> None:
        async with self._controls:
            if self.runner.running or self.live.active:
                return
            self.live.clear()  # the replay takes the console stream back from a finished live run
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

    async def reset_replay(self) -> None:
        """Silently rewind the offline replay (no event), e.g. when a live run takes over."""
        async with self._controls:
            await self.runner.restart()

    async def restart_run(self, *, play: bool = False) -> None:
        async with self._controls:
            if self.live.active:
                return
            self.live.clear()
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
    def blue_handoff_blocker(self) -> str | None:
        """Why a confirmed Red finding would NOT be handed to Blue, or ``None`` if it would.

        Blue only runs when ``ARES_BLUE_LIVE=1``, the engine is the real one (not the offline
        stub) and its source tree to patch exists. Pure and cheap (no model call).
        """
        if os.environ.get(BLUE_LIVE_ENV_FLAG) != "1":
            return f"{BLUE_LIVE_ENV_FLAG} is not 1"
        if self._blue_config_error:
            return self._blue_config_error
        if isinstance(self.blue_engine, OfflineBlueEngine):
            return "the Blue engine is the offline stub (executes nothing)"
        source = getattr(self.blue_engine, "source_dir", None) or os.environ.get(
            BLUE_SOURCE_ENV, "").strip()
        if not source:
            return f"{BLUE_SOURCE_ENV} is unset: Blue has no source tree to patch"
        if not Path(source).expanduser().is_dir():
            return f"Blue source directory not found: {source}"
        return None

    async def run_red_live(
        self,
        target: Target,
        objective: Objective,
        *,
        hand_to_blue: bool = False,
        blue_cap_usd: float | None = None,
    ) -> AttackTrace:
        """Drive the REAL Red engine against ``target`` and stream its trajectory.

        This is the orchestrator↔Red wiring. Unlike :meth:`start_run` (the
        descriptive replay), this actually invokes ``self.red_engine.run(...)``
        and broadcasts each :class:`~ares.red.engine.Step` as a ``step`` event and
        each :class:`~ares.findings.Finding` as a ``finding`` event, so the console
        shows a real run. The engine is blocking (it drives CAI as a subprocess),
        so it runs in a worker thread and the event loop stays responsive.

        If the engine can report progress (``set_progress``), steps are streamed AS
        they complete and the final trace only adds the ones not yet sent (de-duplicated
        on ``Step.index``); findings always come from the final trace, which is the
        authoritative record.

        With ``hand_to_blue`` each CONFIRMED finding (executed PoC) is handed, one
        remediation per finding, to the Blue engine (:meth:`_remediate_live`); Blue only
        reads and patches source, it never attacks. ``blue_cap_usd`` bounds its spend.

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

        loop = asyncio.get_running_loop()
        streamed: set[int] = set()
        pending: list[concurrent.futures.Future[None]] = []
        self.last_step_at = time.monotonic()
        # Validator fix: a late progress callback (the engine's daemon tailer can fire in
        # the window between the run ending/aborting and set_progress(None) landing, or even
        # into the NEXT run) must not emit a stray step. _on_progress returns early once the
        # run is closed; the flag is set in the finally below.
        closed = False

        def _on_progress(s: Step) -> None:  # worker thread: hand the step to the loop
            if closed:
                return
            streamed.add(s.index)
            pending.append(asyncio.run_coroutine_threadsafe(
                self._emit_step("red", s, _t()), loop))

        set_progress = getattr(self.red_engine, "set_progress", None)
        if callable(set_progress):
            set_progress(_on_progress)
        try:
            trace = await asyncio.to_thread(self.red_engine.run, target, objective)
            await asyncio.gather(*(asyncio.wrap_future(f) for f in pending),
                                 return_exceptions=True)
        except Exception as exc:  # noqa: BLE001 - surface any engine failure to the console
            await self.broadcaster.broadcast(
                log("error", f"Red engine error: {exc}", agent="red", t=_t()))
            await self.broadcaster.broadcast(run_state("idle", t=_t()))
            raise
        finally:
            closed = True
            if callable(set_progress):
                set_progress(None)

        for s in trace.steps:
            if s.index not in streamed:
                await self._emit_step("red", s, _t())

        confirmed = 0
        confirmed_findings: list[Finding] = []
        for f in trace.findings:
            await self.broadcaster.broadcast(finding_from_model(f, t=_t()))
            if f.verdict is Verdict.CONFIRMED:
                confirmed += 1
                confirmed_findings.append(f)
                await self.broadcaster.broadcast(
                    loop_state(f.id, "exploit", note="confirmed by executed PoC", t=_t()))
        await self.broadcaster.broadcast(agent_status("red", "done", t=_t()))

        blue_in = blue_out = 0
        blue_cost = 0.0
        remediated = 0
        if hand_to_blue and confirmed_findings:
            blocker = self.blue_handoff_blocker()
            if blocker is not None:
                await self.broadcaster.broadcast(log(
                    "warn", f"Blue handoff skipped: {blocker}.", agent="orchestrator", t=_t()))
            else:
                before = _blue_usage(self.blue_engine)
                self._apply_blue_cap(blue_cap_usd)
                for f in confirmed_findings:  # at most one remediation per finding
                    if await self._remediate_live(target, f, _t):
                        remediated += 1
                after = _blue_usage(self.blue_engine)
                blue_in, blue_out = after[0] - before[0], after[1] - before[1]
                blue_cost = after[2] - before[2]

        await self.broadcaster.broadcast(usage(
            blue_in, blue_out, round(blue_cost, 6), int(time.monotonic() - start),
            len(trace.steps), t=_t()))
        await self.broadcaster.broadcast(run_state("done", t=_t()))
        blue_note = (
            f", {remediated} patch(es) drafted by Blue (not applied or re-tested)"
            if hand_to_blue else ""
        )
        await self.broadcaster.broadcast(
            log("info",
                f"Red run complete: {len(trace.steps)} steps, "
                f"{len(trace.findings)} findings ({confirmed} confirmed){blue_note}.",
                agent="orchestrator", t=_t()))
        return trace

    def _apply_blue_cap(self, cap_usd: float | None) -> None:
        """Bound Blue's spend for THIS run to ``cap_usd`` on top of what it already spent.

        Blue's meter is cumulative over the engine's life, so the per-run cap is
        ``spent + cap_usd``, never above the engine's own configured cap. A no-op for an
        engine without a meter (a fake).
        """
        meter = getattr(self.blue_engine, "meter", None)
        if meter is None or not hasattr(meter, "cap_usd"):
            return
        if not self._blue_base_known:
            self._blue_base_cap, self._blue_base_known = meter.cap_usd, True
        base = self._blue_base_cap
        if cap_usd is None:
            meter.cap_usd = base
            return
        limit = float(meter.spent_usd) + cap_usd
        meter.cap_usd = limit if base is None else min(base, limit)

    def stop_blue(self) -> None:
        """Operator abort: make Blue's NEXT model call refuse (its in-flight call, if any,
        finishes; it cannot be interrupted). The next run re-derives its cap."""
        meter = getattr(self.blue_engine, "meter", None)
        if meter is not None and hasattr(meter, "cap_usd"):
            # Validator fix: capture the configured base cap BEFORE zeroing. A Stop during
            # the FIRST Red run reaches here before any _apply_blue_cap call, so without this
            # the next run would capture the zeroed cap as the base and pin Blue at $0.
            if not self._blue_base_known:
                self._blue_base_cap, self._blue_base_known = meter.cap_usd, True
            meter.cap_usd = 0.0

    async def _emit_step(self, agent: str, s: Step, t: int, *, limit: int = _CLIP_OBSERVATION,
                         prefix: str = "") -> None:
        """Broadcast ``s`` as a ``step`` event, clipped. The text is data, never interpreted."""
        self.last_step_at = time.monotonic()
        await self.broadcaster.broadcast(step(
            agent, s.index, _clip(s.thought, _CLIP_THOUGHT), _clip(s.action, _CLIP_ACTION),
            prefix + _clip(s.observation, limit), t=t))

    # ----------------------------- blue handoff --------------------------- #
    async def _remediate_live(
        self, target: Target, finding: Finding, _t: Callable[[], int]
    ) -> bool:
        """Hand ONE confirmed ``finding`` to Blue and stream what Blue did. Never raises.

        Blue reads the source and drafts a patch (``blue_engine.remediate``); it does not
        attack, and nothing is re-tested here. Events: ``handoff red->blue``,
        ``agent_status blue``, ``run_state patching``, ``loop_state patch``, Blue's ``step``s
        (the patch as a ``DIFF:`` step) and a ``handoff blue->orchestrator`` brief. A
        ``loop_state retest`` is emitted only if Blue's result carries a re-test verdict.
        Returns whether Blue produced a patch.
        """
        bc = self.broadcaster
        await bc.broadcast(handoff(
            "red", "blue", "confirmed finding",
            directive=(
                f"Finding {finding.id} ({finding.vuln_class.value}"
                f"{', ' + finding.component if finding.component else ''}): {finding.title}. "
                "Read the source, locate the weakness and propose a patch for the whole class "
                "of issue. Do not attack the target."), t=_t()))
        await bc.broadcast(agent_status(
            "blue", "thinking", activity="reading the source and drafting a patch", t=_t()))
        await bc.broadcast(run_state("patching", target=target.base_url, t=_t()))
        await bc.broadcast(loop_state(finding.id, "patch", note="Blue is drafting a patch", t=_t()))
        try:
            result = await asyncio.to_thread(self.blue_engine.remediate, target, finding)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one failed remediation must not lose Red's run
            await bc.broadcast(log(
                "error", f"Blue remediation of {finding.id} failed: {exc}",
                agent="blue", t=_t()))
            await bc.broadcast(agent_status("blue", "idle", t=_t()))
            return False

        proposal = getattr(self.blue_engine, "last_proposal", None)
        patched = False
        for s in result.steps:
            is_patch = s.action == "propose_patch" or s.observation.startswith("diff --git")
            patched = patched or (is_patch and bool(s.observation.strip()))
            await self._emit_step(
                "blue", s, _t(), limit=_CLIP_DIFF if is_patch else _CLIP_OBSERVATION,
                prefix="DIFF:" if is_patch else "")
        if not patched:
            await bc.broadcast(log(
                "warn", f"Blue produced no patch for {finding.id}.", agent="blue", t=_t()))
        rationale = getattr(proposal, "rationale", None) or (
            result.steps[0].thought if result.steps else "")
        await bc.broadcast(handoff(
            "blue", "orchestrator", "patch drafted" if patched else "no patch",
            directive=_clip(rationale, _CLIP_THOUGHT) or None, t=_t()))
        verdict = getattr(proposal, "retest_verdict", None)
        if isinstance(verdict, str) and verdict.strip():  # only a real re-test verdict
            await bc.broadcast(loop_state(
                finding.id, "retest", note=_clip(verdict.strip(), 300), t=_t()))
        await bc.broadcast(agent_status("blue", "done", t=_t()))
        return patched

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

        if intent in {"run", "pause", "restart"} and self.live.active:
            return (
                "A live Red run is in progress. Use the Stop control to end it before "
                "using the replay."
            )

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
