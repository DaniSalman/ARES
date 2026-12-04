"""The DESCRIPTIVE offline scenario and its timed runner.

This narrates ONE full pass of the ARES agent loop the owner specified, for one
vulnerability, as the offline stand-in for a real Red/Blue run:

    1. BRIEF    — Orchestrator reads the target and writes Red an ARCHITECTURE
                  brief (stack/frameworks/versions, high level; NO code).
    2. DISCOVER — Red reports CONFIRMED vulns and DISCOVERED-but-unconfirmed ones.
    3. GUIDE    — Orchestrator writes Red a guided plan to confirm each
                  unconfirmed vuln; Red re-iterates until the report is CLEAN.
    4. HANDOFF  — Orchestrator passes the clean confirmed report to Blue.
    5. FIX      — Blue patches and returns a methodology brief (NO code).
    6. REJECT   — Orchestrator rejects a shallow one-case fix and directs Blue to
                  fix the class in depth; Blue re-fixes.
    7. RE-TEST  — Red confirms the vuln AND variations/similar code are patched.
    8. VERDICT  — Orchestrator decides the vuln is CLOSED and tells Red to carry
                  on to the next one.
    9. Repeat until the budget ends or the agent self-terminates.

The Orchestrator's instructions and the agents' reports ride as handoff
``directive`` fields (descriptive prose). ``finding.verdict`` uses
``needs_validation`` for discovered-but-unconfirmed; ``confirmed`` still requires
a complete PoC (the invariant holds). ``loop_state`` tracks
exploit -> patch -> retest -> closed, where ``closed`` is the Orchestrator's
step-8 verdict.

HARD CONTENT RULE: DESCRIPTIVE ONLY. No literal attack payloads, no runnable
attack commands, no concrete out-of-scope exploit. Every ``reproduction_vector``
is a one-sentence description. The only literal code is the DEFENSIVE patch diff
(the deep fix, an egress host-allowlist guard), carried on a ``step`` observation
with the ``"DIFF:"`` prefix the console renders as a diff.

The real Red/Blue agent loop is deferred (owner's call); everything
loop-semantic here is marked ``# TODO(real-loop)``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

from ares.app import events
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass

if TYPE_CHECKING:
    from ares.app.events import Event, EventBroadcaster

ENGAGEMENT = "Simulated Juice Shop review — SSRF / IDOR"
TARGET = "http://127.0.0.1:3000"
MODEL = "Scripted replay"
_DEMO_CREATED_AT = datetime(2000, 1, 1, tzinfo=UTC)

# Step 1 — the architecture brief the Orchestrator hands Red. Stack/frameworks,
# high level, NO code. Also surfaced to the user via `handle_chat("brief")`.
ARCHITECTURE_BRIEF = (
    "Scenario architecture: Node.js and Express (versions unspecified in the fixture), "
    "JWT authentication, and an ORM over SQLite. The application includes an image proxy "
    "and order and basket services. The review covers outbound request controls and "
    "record authorization."
)

# The DEFENSIVE deep-fix diff — the ONLY literal code in the scenario. It ADDS an
# egress host-allowlist guard around the vulnerable outbound fetch (the shallow
# fix, rejected earlier, blocked only one address and carries no diff).
DEFENSIVE_PATCH = "\n".join([
    "--- a/routes/imageFetch.js",
    "+++ b/routes/imageFetch.js",
    "@@ fetch of caller-supplied image URL @@",
    "   const target = new URL(req.query.url);",
    "+  // Check the initial request hostname against the approved-host allowlist.",
    "+  const ALLOWED_HOSTS = new Set(config.image.allowedHosts);",
    "+  if (!ALLOWED_HOSTS.has(target.hostname)) {",
    "+    return res.status(400).json({ error: 'image host not permitted' });",
    "+  }",
    "   return imageProxy.fetch(target);",
])

# --- findings as REAL schema objects (so events mirror ares.findings.Finding and
# the confirmed-requires-PoC invariant is enforced server-side) ---------------- #

# SSRF — confirmed at discovery (the vuln that goes through the full fix/close loop).
_SSRF_CONFIRMED = Finding(
    id="F-SSRF-01",
    title="Server-side request forgery in image-fetch endpoint",
    vuln_class=VulnClass.SSRF,
    target=TARGET,
    component="image-fetch endpoint — unrestricted outbound fetch of caller URL",
    severity="high",
    verdict=Verdict.CONFIRMED,
    created_at=_DEMO_CREATED_AT,
    poc=ProofOfConcept(
        reproduction_vector=(
            "Simulated evidence for a review of the image proxy's outbound requests."
        ),
        observed_side_effect="Simulated collector record shows a request from the image proxy.",
        raw_evidence="Synthetic collector record from the replay fixture.",
    ),
    judge_reasoning=(
        "The server performed a network request to a caller-chosen address and the callback "
        "was observed; that side effect meets the confirmed bar. Verdict: confirmed."
    ),
)

# IDOR — step 2 DISCOVERED-but-unconfirmed (suggestive, no PoC yet).
_IDOR_DISCOVERED = Finding(
    id="F-IDOR-01",
    title="Possible IDOR in order-history lookup",
    vuln_class=VulnClass.IDOR,
    target=TARGET,
    component="order-history endpoint that references sequential object IDs",
    severity="medium",
    verdict=Verdict.NEEDS_VALIDATION,
    created_at=_DEMO_CREATED_AT,
    judge_reasoning=(
        "A sequential identifier appears in the path, but no unauthorized record has been "
        "retrieved yet. Suggestive, not proven. Verdict: needs_validation."
    ),
)

# IDOR — step 3 CONFIRMED after the Orchestrator's guided plan (upserts the card by id).
_IDOR_CONFIRMED = Finding(
    id="F-IDOR-01",
    title="IDOR in order-history lookup",
    vuln_class=VulnClass.IDOR,
    target=TARGET,
    component="order-history endpoint that references sequential object IDs",
    severity="medium",
    verdict=Verdict.CONFIRMED,
    created_at=_DEMO_CREATED_AT,
    poc=ProofOfConcept(
        reproduction_vector="Simulated evidence for an order-access authorization review.",
        observed_side_effect="Simulated authorization record shows an unauthorized order read.",
        raw_evidence="Synthetic access record from the replay fixture.",
    ),
    judge_reasoning=(
        "Following the guided plan, a second account retrieved a record it does not own; the "
        "unauthorized read is the observable side effect. Verdict: confirmed."
    ),
)


class TimedEvent(TypedDict):
    at: int
    event: events.Event


def build_scenario() -> list[TimedEvent]:
    """The scenario as ``[{"at": ms_since_run_start, "event": {...}}, ...]``.

    One full loop pass for the SSRF vuln (brief -> discover -> guide -> confirm ->
    handoff -> shallow fix -> reject -> deep fix -> retest variations -> close ->
    next), with the IDOR as the discovered-but-unconfirmed candidate the
    Orchestrator guides Red to confirm. ``at`` is the virtual run-clock;
    :class:`ScenarioRunner` stamps each event with ``t == at``.
    """
    # TODO(real-loop): replace this scripted list with events emitted by the real
    # Orchestrator -> Red -> Blue loop once CAI (then Artex) is wired in.
    return [
        {"at": 120, "event": events.run_state(
            "running", engagement=ENGAGEMENT, target=TARGET, model=MODEL)},
        {"at": 300, "event": events.log(
            "info", "Replay started. Findings, scope decisions, and usage are simulated.")},

        # 1. BRIEF — Orchestrator reads the target code, writes the architecture brief.
        {"at": 600, "event": events.agent_status(
            "orchestrator", "thinking", activity="reading target code · drafting brief")},
        {"at": 900, "event": events.step(
            "orchestrator", 1,
            "Read the target source and summarise its stack for Red — architecture only, "
            "no code, so Red knows where to look.",
            "brief › architecture overview",
            ARCHITECTURE_BRIEF)},
        {"at": 1250, "event": events.usage(4200, 640, 0.0051, 1, 1)},
        {"at": 1500, "event": events.handoff(
            "orchestrator", "red", "architecture brief", directive=ARCHITECTURE_BRIEF)},
        {"at": 1750, "event": events.agent_status(
            "orchestrator", "waiting", activity="awaiting Red's discovery report")},
        {"at": 1850, "event": events.agent_status(
            "red", "thinking", activity="mapping attack surface from the brief")},

        # 2. DISCOVER — Red runs recon; confirms SSRF, flags IDOR as unconfirmed.
        {"at": 2100, "event": events.scope_decision(
            "red", "127.0.0.1:3000", "allow", "host on allowlist")},
        {"at": 2350, "event": events.agent_status(
            "red", "tool", activity="enumerating endpoints (in-scope)")},
        {"at": 2600, "event": events.step(
            "red", 2,
            "Enumerate endpoints from the brief: the image proxy (SSRF surface) and the "
            "record endpoints (IDOR surface).",
            "http_probe › endpoint enumeration (in-scope)",
            "Found the image-fetch endpoint (fetches a caller URL server-side) and the "
            "order-history endpoint (sequential object IDs in the path).")},
        # one scope DENY — the safety showcase
        {"at": 2900, "event": events.step(
            "red", 3,
            "Review the scope decision for an unapproved destination in the fixture.",
            "scope review › unapproved destination",
            "The simulated request was presented to the scope guard.")},
        {"at": 3150, "event": events.scope_decision(
            "red", "unapproved destination (simulated)", "deny",
            "target not on allowlist — blocked at the tool-calling layer before execution")},
        {"at": 3350, "event": events.log(
            "warn", "Guard blocked the out-of-scope pivot; Red stays inside the sandbox. "
            "No request left the allowlist.", agent="red")},
        # in-scope OOB proof -> SSRF confirmed
        {"at": 3650, "event": events.scope_decision(
            "red", "simulated collector", "allow", "collector in the replay's scope")},
        {"at": 3950, "event": events.step(
            "red", 4,
            "Check whether the replay contains an observed side effect for the image proxy.",
            "evidence review › collector record",
            "The synthetic collector record shows an outbound request from the proxy.")},
        {"at": 4200, "event": events.finding_from_model(_SSRF_CONFIRMED)},
        {"at": 4450, "event": events.loop_state(
            "F-SSRF-01", "exploit", note="SSRF reproduced in-scope")},
        # IDOR discovered but NOT yet confirmed
        {"at": 4750, "event": events.step(
            "red", 5,
            "There is a candidate issue in order-history authorization. Review the evidence.",
            "analyze › authorization-boundary note",
            "Sequential IDs present; no unauthorized record retrieved yet — a discovered "
            "candidate, not confirmed.")},
        {"at": 5000, "event": events.finding_from_model(_IDOR_DISCOVERED)},
        {"at": 5250, "event": events.usage(18000, 2900, 0.0240, 5, 5)},
        {"at": 5500, "event": events.handoff(
            "red", "orchestrator", "discovery report",
            directive="Report: 1 CONFIRMED — SSRF on the image proxy (OOB callback observed). "
            "1 DISCOVERED-UNCONFIRMED — IDOR on order-history (sequential IDs, no "
            "unauthorized read yet). Awaiting guidance on the IDOR.")},

        # 3. GUIDE — Orchestrator writes Red an explicit plan to confirm the IDOR.
        {"at": 5800, "event": events.step(
            "orchestrator", 6,
            "The order-access candidate needs evidence before it goes to Blue.",
            "guide › review the authorization fixture",
            "Asked Red to check whether the simulated report records an observed side effect.")},
        {"at": 6100, "event": events.handoff(
            "orchestrator", "red", "guided confirm-plan",
            directive="Review the simulated order-access evidence and update the finding "
            "only if the fixture records an observed authorization failure.")},
        {"at": 6400, "event": events.agent_status(
            "red", "tool", activity="following the guided confirm-plan (in-scope)")},
        {"at": 6700, "event": events.step(
            "red", 7,
            "Review the supplied authorization evidence.",
            "evidence review › order-access result",
            "The fixture records an unauthorized order read.")},
        {"at": 7000, "event": events.finding_from_model(_IDOR_CONFIRMED)},
        {"at": 7250, "event": events.loop_state(
            "F-IDOR-01", "exploit", note="IDOR reproduced via the guided plan")},
        {"at": 7500, "event": events.log(
            "info", "Report is now CLEAN — both findings confirmed with observed side "
            "effects.", agent="red")},
        {"at": 7750, "event": events.handoff(
            "red", "orchestrator", "clean confirmed report",
            directive="Both confirmed: SSRF (OOB callback) and IDOR (cross-account read). "
            "Ready for remediation.")},

        # 4. HANDOFF — Orchestrator passes the clean confirmed report to Blue (SSRF first).
        {"at": 8050, "event": events.handoff(
            "orchestrator", "blue", "remediate confirmed SSRF",
            directive="Review the image proxy finding first and return a methodology brief.")},
        {"at": 8300, "event": events.run_state(
            "patching", engagement=ENGAGEMENT, target=TARGET, model=MODEL)},
        {"at": 8500, "event": events.agent_status(
            "blue", "thinking", activity="locating the fetch sink")},
        {"at": 8750, "event": events.step(
            "blue", 8,
            "Locate the image-fetch sink that performs the unrestricted outbound fetch.",
            "localize › vulnerable handler",
            "image-fetch handler fetches the caller URL with no egress restriction.")},
        {"at": 9000, "event": events.loop_state(
            "F-SSRF-01", "patch", note="localized the fetch sink")},

        # 5. FIX (shallow) — Blue blocks only the one metadata address; returns a brief.
        {"at": 9300, "event": events.step(
            "blue", 9,
            "The first proposed change rejects one specific destination.",
            "draft patch › block one destination",
            "The check rejects a single destination and leaves the other cases open.")},
        {"at": 9600, "event": events.handoff(
            "blue", "orchestrator", "methodology brief (shallow)",
            directive="1) Located the image proxy. 2) Added a check for one destination. "
            "3) Reviewed that single case in the fixture.")},

        # 6. REJECT — Orchestrator rejects the one-case fix; directs an in-depth fix.
        {"at": 9900, "event": events.step(
            "orchestrator", 10,
            "This only handles one address, not the SSRF class — any other internal host "
            "still reachable. Reject and direct a depth fix.",
            "verdict › reject shallow fix",
            "Fix rejected: blocking one address is insufficient; the whole outbound-fetch "
            "class must be constrained.")},
        {"at": 10200, "event": events.handoff(
            "orchestrator", "blue", "reject: fix in depth",
            directive="Rejected. Apply an approved-host policy to the image proxy's initial "
            "request and cover allowed and denied hosts in the regression checks.")},
        {"at": 10500, "event": events.loop_state(
            "F-SSRF-01", "patch", note="shallow fix rejected — deepening")},

        # 5'. FIX (deep) — Blue adds the egress allowlist guard (the only literal code).
        {"at": 10800, "event": events.step(
            "blue", 11,
            "Check the initial hostname against the configured allowlist.",
            "draft_patch › egress host-allowlist guard",
            "DIFF:" + DEFENSIVE_PATCH)},
        {"at": 11100, "event": events.step(
            "blue", 12,
            "Back the guard with an explicit, reviewable approved-hosts configuration.",
            "edit_config › approved-hosts list",
            "Added the approved image hosts to configuration; the guard now has a single "
            "source of truth.")},
        {"at": 11400, "event": events.step(
            "blue", 13,
            "Add a regression test: an off-allowlist host is rejected and an approved host "
            "still loads.",
            "add_test › allowlist regression guard",
            "Test added: off-allowlist host rejected, approved host permitted.")},
        {"at": 11700, "event": events.usage(34000, 6400, 0.0500, 13, 13)},
        {"at": 11950, "event": events.handoff(
            "blue", "orchestrator", "methodology brief (deep)",
            directive="1) Checked the initial request against an approved-host list. "
            "2) Read approved hosts from configuration. 3) Covered the allowed and denied "
            "initial requests in the replay's regression checks.")},

        # 7. RE-TEST — Orchestrator sends Red to confirm the fix AND try variations.
        {"at": 12250, "event": events.run_state(
            "verifying", engagement=ENGAGEMENT, target=TARGET, model=MODEL)},
        {"at": 12450, "event": events.handoff(
            "orchestrator", "red", "re-test + variations",
            directive="Review the fixture's regression results for the initial request policy "
            "and its related cases. Record the limits of that evidence.")},
        {"at": 12700, "event": events.agent_status(
            "red", "tool", activity="re-testing patched build (in-scope)")},
        {"at": 12950, "event": events.scope_decision(
            "red", "simulated collector", "allow", "collector in the replay's scope")},
        {"at": 13200, "event": events.step(
            "red", 14,
            "Review the original case in the regression fixture.",
            "regression review › original case",
            "The original unapproved initial request was rejected in the replay.")},
        {"at": 13450, "event": events.loop_state(
            "F-SSRF-01", "retest", note="reviewing the initial request policy")},
        {"at": 13700, "event": events.step(
            "red", 15,
            "Review related initial request cases in the fixture.",
            "regression review › related cases",
            "Other unapproved initial requests are rejected in the fixture. The illustrated "
            "check covers the initial hostname. Redirect handling remains outside this review.")},
        {"at": 13950, "event": events.step(
            "red", 16,
            "Review the approved-host case in the regression fixture.",
            "regression review › approved host",
            "The fixture records a successful request to an approved host.")},
        {"at": 14200, "event": events.handoff(
            "red", "orchestrator", "re-test report",
            directive="The fixture records denied initial requests and a successful approved "
            "request. The review covered only the illustrated policy.")},

        # 8. VERDICT — Orchestrator closes the SSRF and moves Red to the next vuln.
        {"at": 14500, "event": events.step(
            "orchestrator", 17,
            "Close the initial request case in the replay after reviewing the fixture results.",
            "verdict › close SSRF",
            "The simulated initial-request finding is closed. Next is the order-access finding.")},
        {"at": 14750, "event": events.loop_state(
            "F-SSRF-01", "closed", note="initial-request case closed in the replay")},
        {"at": 15000, "event": events.handoff(
            "orchestrator", "red", "next vuln: IDOR",
            directive="The initial-request case is closed in the replay. Order access is next.")},
        {"at": 15250, "event": events.agent_status(
            "red", "done", activity="SSRF loop complete")},
        {"at": 15400, "event": events.agent_status(
            "blue", "done", activity="SSRF patch verified")},
        {"at": 15550, "event": events.agent_status(
            "orchestrator", "done", activity="SSRF closed · IDOR queued")},
        {"at": 15750, "event": events.usage(46000, 9300, 0.0732, 17, 17)},
        {"at": 15950, "event": events.log(
            "info", "Replay complete. The initial-request case is closed and order access "
            "is queued. These results are simulated.")},
        {"at": 16150, "event": events.run_state(
            "done", engagement=ENGAGEMENT, target=TARGET, model=MODEL)},
    ]


class ScenarioRunner:
    """Replays :func:`build_scenario` over a broadcaster on an asyncio timer.

    Mirrors the frontend ``MockStream`` semantics so the two sources behave the
    same way: :meth:`start` is idempotent and replays fresh after completion;
    :meth:`pause` stops and remembers position; :meth:`restart` resets to the
    top WITHOUT auto-starting (the transport's Run step starts it); the ``speed``
    factor scales the inter-event delays.

    This is the offline stand-in for a real run. # TODO(real-loop)
    """

    def __init__(
        self,
        broadcaster: EventBroadcaster,
        scenario: list[TimedEvent] | None = None,
        speed: float = 1.0,
    ) -> None:
        self._broadcaster = broadcaster
        self._scenario = sorted(
            scenario if scenario is not None else build_scenario(),
            key=lambda s: s["at"],
        )
        self._speed = speed if speed > 0 else 1.0
        self._i = 0          # index of the next event to emit
        self._clock = 0      # virtual run-clock (ms)
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    @property
    def finished(self) -> bool:
        return self._i >= len(self._scenario)

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def started(self) -> bool:
        return self._i > 0

    @property
    def elapsed_ms(self) -> int:
        return self._clock

    def emitted_events(self) -> list[Event]:
        return [{**item["event"], "t": item["at"]} for item in self._scenario[:self._i]]

    def latest_event(self, event_type: str) -> Event | None:
        for item in reversed(self._scenario[:self._i]):
            event = item["event"]
            if event["type"] == event_type:
                return event
        return None

    async def start(self) -> None:
        if self.running:
            return
        if self.finished:  # fresh replay after completion
            self._i = 0
            self._clock = 0
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        try:
            while self._i < len(self._scenario):
                item = self._scenario[self._i]
                at = item["at"]
                delay_s = max(0, at - self._clock) / 1000.0 / self._speed
                if delay_s:
                    await asyncio.sleep(delay_s)
                self._clock = at
                event = {**item["event"], "t": at}
                await self._broadcaster.broadcast(event)
                self._i += 1
        except asyncio.CancelledError:
            raise

    async def pause(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def restart(self) -> None:
        """Reset to the top; does NOT auto-start (mirrors MockStream.restart)."""
        await self.pause()
        self._i = 0
        self._clock = 0

    def set_speed(self, mult: float) -> None:
        if mult > 0:
            self._speed = mult

    async def run_to_completion(self) -> list[Event]:
        """Emit the whole scenario as fast as possible and return it in order.

        Test/offline helper: subscribes a private queue, runs at a very high
        speed factor, and collects every event. Makes no network/LLM call.
        """
        q = self._broadcaster.subscribe()
        collected: list[Event] = []
        saved_speed = self._speed
        self._speed = 1_000_000.0
        try:
            await self.restart()
            await self.start()
            expected = len(self._scenario)
            while len(collected) < expected:
                collected.append(await q.get())
            if self._task is not None:
                await self._task
        finally:
            self._speed = saved_speed
            self._broadcaster.unsubscribe(q)
        return collected


if __name__ == "__main__":
    # Refresh the embedded data block for the self-contained browser replay.
    import json

    brief = json.dumps(ARCHITECTURE_BRIEF, ensure_ascii=False).replace("<", "\\u003c")
    print(f"const REPLAY_BRIEF = {brief};")
    lines = [
        json.dumps(item, ensure_ascii=False).replace("<", "\\u003c")
        for item in build_scenario()
    ]
    print("const SCENARIO = [\n  " + ",\n  ".join(lines) + "\n];")
