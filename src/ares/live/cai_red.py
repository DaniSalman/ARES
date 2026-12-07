"""Bridge the ratified ``CaiRedEngine`` into the loop's Red seam (ADR-0001).

The review-first loop drives Red through a fixed surface (``create_task``,
``import_findings``, ``import_finding_detail``, ``export_report``,
``import_finding_traffic``, ``poll_task``, ``steer``, ``chat_status``,
``import_activity``) originally shaped around ARTEX. This adapter implements
exactly that surface but delegates each run to
:class:`ares.red.cai_engine.CaiRedEngine` -- the ratified "our CAI" foundation
(ADR-0001), which drives cai-framework's ``redteam_agent`` as a subprocess inside
a hardened container and returns a schema-validated :class:`AttackTrace`.

Design notes:

* **One ``create_task`` == one ``CaiRedEngine.run``.** CAI runs synchronously and
  one-shot, so a task is "complete" the moment the run returns; chat turns settle
  at once and steering is a no-op ack.
* **Loopback target.** ``CaiRedEngine`` reaches the candidate on the host loopback
  via ``host.docker.internal`` and re-checks scope with the default (loopback)
  allowlist, so the candidate URL is normalized to ``127.0.0.1`` before the run.
* **No confirmation laundering.** A finding's native ``verdict`` is carried through
  as the native claim only; this adapter never upgrades a review to a confirmation
  (the loop keeps native-claim / review / execution / verification separate).
* This is NOT an ``ArtexAdapter`` subclass -- it duck-types the same surface, so
  ARTEX (ADR-0022) stays available unchanged behind ``RED_BACKEND=artex``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ares.findings import VulnClass
from ares.game.artex_adapter import (
    ActivityPage,
    ArtexError,
    ArtexTaskRef,
    ArtexTaskStatus,
    ChatAck,
    ChatStatus,
    FindingDetail,
    FindingSummary,
    ReportExport,
)
from ares.game.contracts import EvidenceRef, Provenance
from ares.red.cai_engine import CaiRedEngine
from ares.red.engine import Objective, Target
from ares.scope import ScopeError

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.findings import Finding
    from ares.game.artex_adapter import TaskSpec
    from ares.game.evidence import EvidenceStore
    from ares.game.journal import Journal
    from ares.red.engine import AttackTrace, RedEngine
    from ares.scope import ScopeGuard

# Default objective: the classes the loop assesses on ClassMate (headline IDOR,
# plus SQLi/SSRF and a catch-all). The engine clamps the turn budget itself.
_DEFAULT_CLASSES: tuple[VulnClass, ...] = (
    VulnClass.IDOR, VulnClass.SQLI, VulnClass.SSRF, VulnClass.OTHER,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _ScopedCaiRedEngine(CaiRedEngine):
    """A ``CaiRedEngine`` that appends the loop's operator brief to CAI's prompt.

    The base engine builds a generic prompt from ``objective.vuln_classes`` only,
    so on a cheap/fast model Red can burn its whole budget just discovering the
    app's API surface. The loop already authors a scoping ``goal`` (entry points,
    auth flow, which object classes to test for cross-user access) -- legitimate
    pentest scoping, NOT the vulnerability's location -- so thread it through.

    ``_brief`` is set by the adapter before each ``run`` (one brief per task).
    """

    def __init__(self) -> None:
        super().__init__()
        self._brief = ""

    def _build_prompt(self, target: Target, objective: Objective) -> str:
        base = super()._build_prompt(target, objective)
        if not self._brief:
            return base
        # CAI keeps only the text before the first ';' (command-chaining), so
        # sanitize the appended brief exactly as the base prompt is sanitized.
        extra = ("OPERATOR SCOPING (authorized; the app's public API surface, "
                 f"not the flaw's location): {self._brief}")
        extra = extra.replace("; ", ". ").replace(";", ",")
        return f"{base}\n\n{extra}"


def _loopback(url: str) -> str:
    """Normalize a candidate URL to the loopback host the Red sandbox reaches.

    ComposeSandbox publishes the candidate on ``0.0.0.0`` and hands ARTEX a
    docker0-gateway URL (``172.17.0.1``). ``CaiRedEngine`` instead reaches the
    host loopback via ``host.docker.internal`` and re-checks scope against the
    loopback allowlist, so collapse the gateway spelling back to ``127.0.0.1``.
    """
    return url.replace("172.17.0.1", "127.0.0.1").replace("0.0.0.0", "127.0.0.1")  # noqa: S104 - rewriting a URL spelling, not binding a socket


def _label(value: object, default: str, limit: int = 200) -> str:
    text = str(value).strip() if value is not None else ""
    return (text or default)[:limit]


class CaiRedAdapter:
    """Runs the ratified ``CaiRedEngine`` as the loop's Red, exposing the seam."""

    def __init__(
        self,
        scope_guard: ScopeGuard,
        journal: Journal,
        evidence: EvidenceStore,
        *,
        engine: RedEngine | None = None,
        vuln_classes: tuple[VulnClass, ...] = _DEFAULT_CLASSES,
        max_steps: int = 40,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._scope = scope_guard
        self._journal = journal
        self._evidence = evidence
        # CaiRedEngine imports no ``cai`` at load; it drives CAI as a subprocess.
        self._engine: RedEngine = engine or _ScopedCaiRedEngine()
        self._classes = vuln_classes
        self._max_steps = max_steps
        self._clock = clock
        self._traces: dict[str, AttackTrace] = {}
        self._findings: dict[str, Finding] = {}
        self._counter = 0
        self._activity_done: set[str] = set()

    def _prov(self, note: str | None = None) -> Provenance:
        return Provenance(recorded_by="cai", recorded_at=self._clock(), note=note)

    # -- lifecycle: a task IS one CaiRedEngine run against the target -------
    def create_task(self, spec: TaskSpec, *, deployment_id: str | None = None) -> ArtexTaskRef:
        # The ComposeSandbox advertises the candidate at the docker0-gateway spelling
        # (172.17.0.1); CaiRedEngine instead reaches the SAME local app over the host
        # loopback (host.docker.internal) and re-checks scope there. Collapse the
        # gateway/0.0.0.0 spelling to loopback FIRST, then scope-check the URL that is
        # actually attacked, so the authorized 127.0.0.1 target passes while any truly
        # off-host target still fails (``_loopback`` rewrites only the local spellings,
        # leaving every other host for the allowlist to reject).
        base_url = _loopback(spec.target)
        try:
            host = self._scope.check(base_url)
        except ScopeError as exc:
            raise ArtexError(f"refusing to run CAI against an out-of-scope target: {exc}") from exc
        self._counter += 1
        task_id = f"cai{self._counter}"
        target = Target(base_url=base_url, host=host)
        objective = Objective(vuln_classes=self._classes, max_steps=self._max_steps)
        # Thread the loop's operator scoping brief into CAI's prompt (if supported).
        if isinstance(self._engine, _ScopedCaiRedEngine):
            self._engine._brief = spec.goal
        intent = self._journal.record_intent(
            "cai_run", payload={"target_host": host, "deployment_id": deployment_id,
                                "vuln_classes": [vc.value for vc in self._classes]},
            detail=spec.goal[:120],
        )
        try:
            trace = self._engine.run(target, objective)
        except Exception as exc:  # noqa: BLE001 - journal the failure, surface as ArtexError
            self._journal.record_result(intent.entry_id, "failed",
                                        payload={"error": f"{type(exc).__name__}: {exc}"[:300]})
            raise ArtexError(f"CAI Red run failed: {type(exc).__name__}: {exc}") from exc
        self._traces[task_id] = trace
        for f in trace.findings:
            self._findings[f.id] = f
        self._journal.record_result(
            intent.entry_id, "ok",
            payload={"findings": len(trace.findings), "steps": len(trace.steps)},
        )
        return ArtexTaskRef(
            task_id=task_id, artex_revision="cai-redteam", target_host=host,
            deployment_id=deployment_id, provenance=self._prov("ratified CaiRedEngine (ADR-0001)"),
        )

    def poll_task(self, ref: ArtexTaskRef) -> ArtexTaskStatus:
        # A CAI run is synchronous: by the time a ref exists, the run has finished.
        return ArtexTaskStatus(task_id=ref.task_id, native_status="done", paused=False,
                               in_flight=False, end_reason="completed")

    def close_task(self, ref: ArtexTaskRef, action: str = "pause") -> ArtexTaskStatus:
        return self.poll_task(ref)

    # -- imports ------------------------------------------------------------
    def import_findings(self, ref: ArtexTaskRef, *, limit: int = 200) -> tuple[FindingSummary, ...]:
        trace = self._traces.get(ref.task_id)
        if trace is None:
            return ()
        out: list[FindingSummary] = []
        for f in trace.findings[:limit]:
            out.append(FindingSummary(
                finding_id=f.id,
                title=_label(f.title, "CAI finding", 256),
                vuln_class=f.vuln_class.value,
                severity=_label(f.severity, "medium", 32),
                # Native claim ONLY: the engine's verdict, never a loop confirmation.
                native_status=f.verdict.value,
            ))
        return tuple(out)

    def import_finding_detail(self, summary: FindingSummary) -> FindingDetail:
        f = self._findings.get(summary.finding_id)
        # missing_binding is marked explicitly: True when there is no executed PoC
        # (no observable side effect bound to this finding), never invented.
        missing = f is None or f.poc is None
        return FindingDetail(
            summary=summary, native_status=summary.native_status, report_stale=False,
            missing_binding=missing,
            confidence_rationale=(f.judge_reasoning if f is not None else None),
            provenance=self._prov(),
        )

    def export_report(self, ref: ArtexTaskRef) -> ReportExport:
        trace = self._traces.get(ref.task_id)
        report = _render_report(trace) if trace is not None else "(CAI produced no report)"
        intent = self._journal.record_intent("cai_export_report", payload={"task": ref.task_id})
        evidence_ref = self._evidence.put(
            report, kind="report", record_id=f"cai-report-{ref.task_id}")
        self._journal.record_result(intent.entry_id, "ok", refs=(evidence_ref,),
                                    payload={"sha256": evidence_ref.sha256})
        return ReportExport(task_id=ref.task_id, evidence_ref=evidence_ref,
                            note="CaiRedEngine redteam_agent report (DeepSeek, sandboxed)",
                            provenance=self._prov())

    def import_finding_traffic(self, finding_id: str) -> tuple[EvidenceRef, ...]:
        f = self._findings.get(finding_id)
        poc = f.poc if f is not None else None
        blob = json.dumps({
            "reproduction_vector": poc.reproduction_vector if poc else None,
            "observed_side_effect": poc.observed_side_effect if poc else None,
            "tool": poc.tool if poc else None,
            "raw_evidence": poc.raw_evidence if poc else None,
        }, sort_keys=True)
        ref = self._evidence.put(blob, kind="request_response",
                                 record_id=f"cai-traffic-{finding_id}")
        return (ref,)

    def import_activity(self, ref: ArtexTaskRef, since: int = 0) -> ActivityPage:
        trace = self._traces.get(ref.task_id)
        if ref.task_id in self._activity_done or trace is None:
            return ActivityPage(entries=(), next_cursor=since, persisted=None)
        blob = json.dumps([
            {"index": s.index, "thought": s.thought, "action": s.action,
             "observation": s.observation} for s in trace.steps
        ], sort_keys=True)
        persisted = self._evidence.put(blob, kind="trace", record_id=f"cai-activity-{ref.task_id}")
        self._journal.record_event("cai_activity", payload={"task_id": ref.task_id,
                                                            "steps": len(trace.steps)},
                                   refs=(persisted,))
        self._activity_done.add(ref.task_id)
        return ActivityPage(entries=(), next_cursor=since + 1, persisted=persisted)

    # -- steering (synchronous one-shot: a 202 ack, turn already settled) ---
    def steer(self, ref: ArtexTaskRef, brief: str, *, phase_closed: bool = False) -> ChatAck:
        if phase_closed:
            raise ArtexError("refusing to steer a CAI task whose phase closure has begun")
        self._journal.record_intent("cai_steer", payload={"task_id": ref.task_id},
                                    detail=brief[:200])
        return ChatAck(task_id=ref.task_id, http_status=202, accepted=True,
                       note="CaiRedEngine runs one-shot; the result is already imported")

    def chat_status(self, ref: ArtexTaskRef) -> ChatStatus:
        return ChatStatus(task_id=ref.task_id, busy=False, turn_complete=True, error=None)


def _render_report(trace: AttackTrace) -> str:
    """A compact text report from the trace: findings first, then the trajectory."""
    lines: list[str] = [f"# CAI redteam report — target {trace.target.base_url}", ""]
    lines.append(f"## Findings ({len(trace.findings)})")
    for f in trace.findings:
        lines.append(f"- [{f.verdict.value}] {f.vuln_class.value} / {f.severity}: {f.title}")
        if f.component:
            lines.append(f"    component: {f.component}")
        if f.poc is not None:
            lines.append(f"    repro: {f.poc.reproduction_vector[:400]}")
            lines.append(f"    effect: {f.poc.observed_side_effect[:400]}")
    lines += ["", f"## Trajectory ({len(trace.steps)} steps)"]
    for s in trace.steps:
        lines.append(f"{s.index}. {s.action}")
        if s.observation:
            lines.append(f"    -> {s.observation[:300]}")
    return "\n".join(lines)
