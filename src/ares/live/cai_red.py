"""A sandboxed-CAI Red adapter, drop-in for the loop's ARTEX seam (ADR 0023).

The review-first loop drives Red through a fixed surface (`create_task`,
`import_findings`, `import_finding_detail`, `export_report`,
`import_finding_traffic`, `poll_task`, `steer`, `chat_status`, `import_activity`).
This adapter implements exactly that surface, backed by the **sandboxed CAI
container** (`ares-cai:run`): each `create_task` runs CAI's web-pentester agent
(DeepSeek) against the authorized target, and the result's findings/report/
trajectory are mapped into the loop's records. CAI runs synchronously, so a task
is "complete" as soon as the run returns and chat turns settle at once.

Scope is enforced before any run (the target host must pass the scope guard), and
CAI itself is confined to the container. This class is NOT an `ArtexAdapter`
subclass — it is an independent backend selected behind ADR 0023, so ARTEX
(ADR 0022) stays available unchanged.
"""

from __future__ import annotations

import json
import subprocess  # noqa: S404 - fixed `docker run` argv, never a shell
from datetime import UTC, datetime
from typing import TYPE_CHECKING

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
from ares.scope import ScopeError

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.game.artex_adapter import TaskSpec
    from ares.game.evidence import EvidenceStore
    from ares.game.journal import Journal
    from ares.scope import ScopeGuard

_MARKER = "__ARES_CAI_RESULT__"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _label(value: object, default: str, limit: int = 200) -> str:
    text = str(value).strip() if value is not None else ""
    return (text or default)[:limit]


class CaiRedAdapter:
    """Runs CAI (sandboxed) as the loop's Red agent, exposing the ARTEX surface."""

    def __init__(
        self,
        scope_guard: ScopeGuard,
        journal: Journal,
        evidence: EvidenceStore,
        *,
        deepseek_key: str,
        image: str = "ares-cai:run",
        # LiteLLM provider-qualified name. CAI calls the model via LiteLLM, which needs
        # the "<provider>/" prefix; a bare "deepseek-chat" raises BadRequestError and the
        # LiteLLM failure handler then spins at 100% CPU. Keep the prefix.
        model: str = "deepseek/deepseek-chat",
        openai_base_url: str = "https://api.deepseek.com",
        network: str = "bridge",
        max_turns: int = 26,
        timeout_s: float = 1800.0,
        run_docker: Callable[[list[str], float], tuple[str, int]] | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._scope = scope_guard
        self._journal = journal
        self._evidence = evidence
        self._key = deepseek_key
        self._image = image
        self._model = model
        self._base = openai_base_url
        self._network = network
        self._max_turns = max_turns
        self._timeout = timeout_s
        self._run_docker = run_docker or _default_run_docker
        self._clock = clock
        self._runs: dict[str, dict] = {}
        self._counter = 0
        self._activity_done: set[str] = set()

    def _prov(self, note: str | None = None) -> Provenance:
        return Provenance(recorded_by="cai", recorded_at=self._clock(), note=note)

    # -- lifecycle: a task IS one CAI run against the target ----------------
    def create_task(self, spec: TaskSpec, *, deployment_id: str | None = None) -> ArtexTaskRef:
        try:
            host = self._scope.check(spec.target)
        except ScopeError as exc:
            raise ArtexError(f"refusing to run CAI against an out-of-scope target: {exc}") from exc
        self._counter += 1
        task_id = f"cai{self._counter}"
        intent = self._journal.record_intent(
            "cai_run", payload={"target_host": host, "deployment_id": deployment_id},
            detail=spec.goal[:120],
        )
        result = self._run_cai(spec.target, spec.goal)
        self._runs[task_id] = result
        self._journal.record_result(
            intent.entry_id, "ok" if result.get("ok") else "failed",
            payload={"findings": len(result.get("findings", [])),
                     "elapsed_s": result.get("elapsed_s"), "error": result.get("error")},
        )
        return ArtexTaskRef(
            task_id=task_id, artex_revision="cai-0.5.10", target_host=host,
            deployment_id=deployment_id, provenance=self._prov("sandboxed CAI web_pentester"),
        )

    def _run_cai(self, target: str, goal: str) -> dict:
        argv = [
            "docker", "run", "--rm", "--network", self._network,
            "-e", f"CAI_TARGET_URL={target}", "-e", f"CAI_GOAL={goal}",
            "-e", f"CAI_MAX_TURNS={self._max_turns}", "-e", f"CAI_MODEL={self._model}",
            "-e", f"OPENAI_API_KEY={self._key}", "-e", f"OPENAI_BASE_URL={self._base}",
            # LiteLLM's "deepseek/" provider authenticates from DEEPSEEK_API_KEY.
            "-e", f"DEEPSEEK_API_KEY={self._key}",
            self._image,
        ]
        stdout, rc = self._run_docker(argv, self._timeout)
        return _parse_result(stdout, rc)

    def poll_task(self, ref: ArtexTaskRef) -> ArtexTaskStatus:
        # A CAI run is synchronous: by the time a ref exists, the run has finished.
        return ArtexTaskStatus(task_id=ref.task_id, native_status="done", paused=False,
                               in_flight=False, end_reason="completed")

    def close_task(self, ref: ArtexTaskRef, action: str = "pause") -> ArtexTaskStatus:
        return self.poll_task(ref)

    # -- imports ------------------------------------------------------------
    def import_findings(self, ref: ArtexTaskRef, *, limit: int = 200) -> tuple[FindingSummary, ...]:
        result = self._runs.get(ref.task_id, {})
        out: list[FindingSummary] = []
        for i, f in enumerate(result.get("findings", [])[:limit]):
            out.append(FindingSummary(
                finding_id=f"{ref.task_id}-f{i}",
                title=_label(f.get("title"), "CAI finding", 256),
                vuln_class=_label(f.get("vuln_class"), "other", 64),
                severity=_label(f.get("severity"), "medium", 32),
                native_status="reported",
            ))
        return tuple(out)

    def import_finding_detail(self, summary: FindingSummary) -> FindingDetail:
        return FindingDetail(
            summary=summary, native_status="reported", report_stale=False,
            missing_binding=False, provenance=self._prov(),
        )

    def export_report(self, ref: ArtexTaskRef) -> ReportExport:
        result = self._runs.get(ref.task_id, {})
        report = result.get("report") or "(CAI produced no report)"
        intent = self._journal.record_intent("cai_export_report", payload={"task": ref.task_id})
        evidence_ref = self._evidence.put(
            report, kind="report", record_id=f"cai-report-{ref.task_id}")
        self._journal.record_result(intent.entry_id, "ok", refs=(evidence_ref,),
                                    payload={"sha256": evidence_ref.sha256})
        return ReportExport(task_id=ref.task_id, evidence_ref=evidence_ref,
                            note="CAI web_pentester report (DeepSeek, sandboxed)",
                            provenance=self._prov())

    def import_finding_traffic(self, finding_id: str) -> tuple[EvidenceRef, ...]:
        task_id, _, idx = finding_id.rpartition("-f")
        result = self._runs.get(task_id, {})
        findings = result.get("findings", [])
        try:
            finding = findings[int(idx)]
        except (ValueError, IndexError):
            finding = {}
        blob = json.dumps({"evidence": finding.get("evidence"),
                           "trajectory": result.get("trajectory", [])}, sort_keys=True)
        ref = self._evidence.put(blob, kind="request_response",
                                 record_id=f"cai-traffic-{finding_id}")
        return (ref,)

    def import_activity(self, ref: ArtexTaskRef, since: int = 0) -> ActivityPage:
        result = self._runs.get(ref.task_id, {})
        if ref.task_id in self._activity_done or not result:
            return ActivityPage(entries=(), next_cursor=since, persisted=None)
        blob = json.dumps(result.get("trajectory", []), sort_keys=True)
        persisted = self._evidence.put(blob, kind="trace", record_id=f"cai-activity-{ref.task_id}")
        self._journal.record_event("cai_activity", payload={"task_id": ref.task_id},
                                   refs=(persisted,))
        self._activity_done.add(ref.task_id)
        return ActivityPage(entries=(), next_cursor=since + 1, persisted=persisted)

    # -- steering (synchronous: a 202 ack, turn settles at once) ------------
    def steer(self, ref: ArtexTaskRef, brief: str, *, phase_closed: bool = False) -> ChatAck:
        if phase_closed:
            raise ArtexError("refusing to steer a CAI task whose phase closure has begun")
        self._journal.record_intent("cai_steer", payload={"task_id": ref.task_id},
                                    detail=brief[:200])
        return ChatAck(task_id=ref.task_id, http_status=202, accepted=True,
                       note="CAI runs synchronously; the result is already imported")

    def chat_status(self, ref: ArtexTaskRef) -> ChatStatus:
        return ChatStatus(task_id=ref.task_id, busy=False, turn_complete=True, error=None)


def _default_run_docker(argv: list[str], timeout: float) -> tuple[str, int]:
    done = subprocess.run(  # noqa: S603 - fixed docker argv, no shell
        argv, capture_output=True, text=True, check=False, timeout=timeout)
    return done.stdout + "\n" + done.stderr, done.returncode


def _parse_result(stdout: str, rc: int) -> dict:
    if _MARKER in stdout:
        tail = stdout.split(_MARKER, 1)[1].strip().splitlines()
        for line in tail:
            line = line.strip()
            if line.startswith("{"):
                try:
                    return json.loads(line)
                except json.JSONDecodeError:
                    continue
    return {"ok": False, "error": f"no CAI result (rc={rc}); tail: {stdout[-500:]}",
            "findings": [], "report": "", "trajectory": []}
