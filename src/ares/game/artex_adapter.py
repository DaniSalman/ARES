"""Adapter to the real, pinned ARTEX product as the loop's Red system (R03).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md`` (§8); the
product decision and the pin are recorded in ADR 0022
(``docs/decisions/0022-artex-as-red-via-adapter.md``).

ARTEX runs as its **own service** (AGPL-3.0; ARES is MIT). This module never
embeds or vendors ARTEX — it speaks ARTEX's native HTTP API through a small
:class:`ArtexTransport` seam and *imports* the results, preserving ARTEX's own
planner, workers, graph, memory, reports and chat. The adapter:

* **launches / polls / closes version-bound tasks** — every task is bound to the
  pinned ARTEX revision and (once there is one) a candidate deployment id, so a
  result can never be attributed to the wrong build;
* **imports activity, findings, reports, PoCs and bound traffic** with durable
  cursors and content hashes (immutable exports via :class:`EvidenceStore`), so
  a later ARTEX edit cannot rewrite what the planner/Blue actually received;
* **records the instance's effective runtime config**, including which worker
  prompt *variant* is active and whether capture/binding are really on;
* preserves every native status/verdict/`poe_level` as an axis-1
  :class:`~ares.game.contracts.NativeClaim` — **never** an ARES confirmation.

There is **no universal verifier here.** The adapter imports claims and evidence;
an ARES ``confirmed`` verdict only ever comes from executed evidence elsewhere
(``contracts`` axes 3/4). Every outbound target is fenced by the scope guard
before a socket opens.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import AwareDatetime, Field

from ares.game.contracts import (
    EvidenceRef,
    Id,
    Label,
    NativeClaim,
    Provenance,
    Text,
    _Record,
)
from ares.scope import ScopeError, ScopeGuard

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from ares.game.evidence import EvidenceStore
    from ares.game.journal import Journal

# ARTEX's notes field is capped at 4,000 chars at the pin (handoff §8.5).
_RETEST_NOTES_MAX = 4000


class ArtexError(RuntimeError):
    """An ARTEX interaction that cannot be honoured as asked (e.g. out of scope)."""


class ArtexVariant(StrEnum):
    """Which worker-prompt build the instance runs (ADR 0022 "ARTEX variants")."""

    STOCK = "stock"
    TIER1_PAGE_SOURCE = "tier1_page_source"
    UNKNOWN = "unknown"  # the adapter could not establish it — recorded, not guessed


# --------------------------------------------------------------------------- #
# The transport seam (ARTEX is a separate service)
# --------------------------------------------------------------------------- #
class PostAck(_Record):
    """A POST result where the HTTP status carries meaning (202 accepted ≠ done)."""

    status: int
    body: dict[str, object] = Field(default_factory=dict)


@runtime_checkable
class ArtexTransport(Protocol):
    """The native ARTEX HTTP operations the adapter needs (handoff §8.1).

    An implementation is a thin HTTP client against the pinned ARTEX API; it
    lives outside this module so the adapter stays offline-testable and ARTEX
    stays a separate process. Methods return parsed JSON (mappings) or raw bytes.
    """

    def get_config(self) -> Mapping[str, object]: ...
    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]: ...
    def get_task(self, task_id: str) -> Mapping[str, object]: ...
    def control_task(self, task_id: str, action: str) -> Mapping[str, object]: ...
    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]: ...
    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]: ...
    def get_finding(self, finding_id: str) -> Mapping[str, object]: ...
    def get_report(self, task_id: str) -> bytes: ...
    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]: ...
    def post_chat(self, task_id: str, message: str) -> PostAck: ...
    def get_chat_status(self, task_id: str) -> Mapping[str, object]: ...
    def create_retest(self, finding_id: str, notes: str) -> PostAck: ...
    def list_retests(self, finding_id: str) -> Mapping[str, object]: ...
    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]: ...


# --------------------------------------------------------------------------- #
# Imported records (native fields preserved verbatim)
# --------------------------------------------------------------------------- #
class ArtexRuntimeConfig(_Record):
    """The *effective* config of the instance the adapter talks to (§8.1, §8.2).

    Source defaults do not establish a running instance, so this is observed, not
    assumed. ``capture_ready`` is the gate the loop cares about: BENCH-006 ran
    with both capture and binding OFF, so its findings had no bound proof.
    """

    base_url: Label
    artex_revision: Label
    worker_prompt_variant: ArtexVariant
    worker_prompt_version: int | None = None
    traffic_capture: bool = False
    agent_traffic_binding: bool = False
    llm_mode: bool = False
    scope_targets: tuple[Label, ...] = ()
    provenance: Provenance
    note: Text | None = None

    @property
    def capture_ready(self) -> bool:
        """True only when actual bound proof is possible (both switches really on)."""
        return self.traffic_capture and self.agent_traffic_binding


class TaskSpec(_Record):
    """What ARES must have ready before a task is created (§8.1).

    The critical target/goal/credentials/timeout/scope are provisioning inputs,
    not late chat. ``credentials_ref`` is a pointer to controller-held secrets —
    never the secret itself (secrets stay out of model-readable records).
    """

    target: Label  # the authorized assessment target (scope-checked before create)
    goal: Text
    structural_scope: tuple[Label, ...] = Field(min_length=1)
    credentials_ref: Id | None = None
    timeout_s: int | None = Field(default=None, ge=1)
    label: Label | None = None


class ArtexTaskRef(_Record):
    """A created task, bound to the ARTEX revision and a candidate deployment.

    Version-bound: ``artex_revision`` plus ``deployment_id`` is how a later import
    proves which build and which candidate a result belongs to.
    """

    task_id: Id
    artex_revision: Label
    target_host: Label  # the normalized host the scope guard approved
    deployment_id: Id | None = None
    provenance: Provenance


class ArtexTaskStatus(_Record):
    """A point-in-time read of a task's lifecycle (§8.1). Quiet ≠ complete."""

    task_id: Id
    native_status: Label
    paused: bool = False
    in_flight: bool = False
    end_reason: Label | None = None

    @property
    def complete(self) -> bool:
        """A task is complete only on an explicit terminal end_reason, never on quiet."""
        return self.end_reason is not None and not self.in_flight


class ActivityEntry(_Record):
    seq: int = Field(ge=0)
    kind: Label
    at: AwareDatetime | None = None
    payload: dict[str, object] = Field(default_factory=dict)


class ActivityPage(_Record):
    """One durable import of activity, with the cursor to resume from (§8.1).

    ``persisted`` is the immutable evidence blob the entries were written to
    *before* the advanced cursor was recorded; None only when the page was empty.
    """

    entries: tuple[ActivityEntry, ...]
    next_cursor: int = Field(ge=0)
    persisted: EvidenceRef | None = None


class FindingSummary(_Record):
    """A task-owned finding list row (§8.2 step 1). Native labels preserved."""

    finding_id: Id  # standalone id (use for detail/traffic/retests)
    task_finding_id: Id | None = None
    graph_node_id: Id | None = None
    title: Label
    vuln_class: Label | None = None
    severity: Label | None = None
    native_status: Label | None = None
    poe_level: Label | None = None


class FindingDetail(_Record):
    """A finding's detailed report metadata with native provenance (§8.2 steps 2-5)."""

    summary: FindingSummary
    report_refs: tuple[EvidenceRef, ...] = ()
    poe_level: Label | None = None
    native_status: Label | None = None
    confidence_rationale: Text | None = None
    counterevidence: Text | None = None
    evidence_version: Label | None = None
    report_evidence_version: Label | None = None
    report_stale: bool = False
    missing_binding: bool = False  # §8.2 step 5: marked explicitly, never invented
    provenance: Provenance

    def native_claim(self) -> NativeClaim:
        """Axis-1 record: what ARTEX *claimed* — preserved, never an ARES truth."""
        return NativeClaim(
            source="artex",
            label=self.native_status or "reported",
            poe_level=self.poe_level,
            rationale=self.confidence_rationale,
            provenance=self.provenance,
        )


class ReportExport(_Record):
    """An immutable export of a task's Markdown report (§8.2 step 6)."""

    task_id: Id
    evidence_ref: EvidenceRef  # hashed bytes in the EvidenceStore
    note: Text | None = None
    provenance: Provenance


class ChatAck(_Record):
    """The result of steering the task main agent (§8.3). 202 = accepted, not done."""

    task_id: Id
    http_status: int
    accepted: bool
    conversation_id: Id | None = None
    note: Text | None = None

    @property
    def completed(self) -> bool:
        """Never true from the ack alone — completion is read from activity (§8.3)."""
        return False


class ChatStatus(_Record):
    """A read of the task main agent's chat state (§8.3). Quiet is not completion."""

    task_id: Id
    busy: bool = False
    turn_complete: bool = False
    error: Label | None = None

    @property
    def settled(self) -> bool:
        """The turn has finished working — an error counts as settled (it will not progress)."""
        return self.error is not None or (self.turn_complete and not self.busy)


class RetestObservation(_Record):
    """A native retest record (§8.5). Native promotion is NOT an ARES oracle."""

    finding_id: Id
    retest_id: Id | None = None
    conversation_id: Id | None = None
    native_verdict: Label | None = None
    tested_version: Label | None = None
    reused: bool = False  # a server-reused active retest: binding must be validated
    binding_validated: bool = False
    evidence_refs: tuple[EvidenceRef, ...] = ()
    provenance: Provenance

    @property
    def held_for_binding(self) -> bool:
        """A reused retest whose deployment binding is unproven is held, not accepted."""
        return self.reused and not self.binding_validated


def _utc_now() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------------- #
# The adapter
# --------------------------------------------------------------------------- #
class ArtexAdapter:
    """Translate authorized controller actions into ARTEX API ops and import results."""

    def __init__(
        self,
        transport: ArtexTransport,
        scope_guard: ScopeGuard,
        journal: Journal,
        evidence: EvidenceStore,
        *,
        base_url: str,
        artex_revision: str,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._t = transport
        self._scope = scope_guard
        self._journal = journal
        self._evidence = evidence
        self._base_url = base_url
        self._revision = artex_revision
        self._clock = clock
        # Fence the ARTEX control plane itself before any call leaves the process.
        self._base_host = self._scope.check(base_url)

    def _prov(self, note: str | None = None) -> Provenance:
        return Provenance(recorded_by="artex", recorded_at=self._clock(), note=note)

    # -- runtime config ----------------------------------------------------
    def observe_runtime_config(self) -> ArtexRuntimeConfig:
        """Read and record the instance's effective config (§8.1, §8.2)."""
        raw = self._t.get_config()
        variant_raw = str(raw.get("worker_prompt_variant", ArtexVariant.UNKNOWN.value))
        try:
            variant = ArtexVariant(variant_raw)
        except ValueError:
            variant = ArtexVariant.UNKNOWN
        scope_raw = raw.get("scope_targets")
        scope_targets = tuple(str(t) for t in scope_raw) if isinstance(scope_raw, list) else ()
        version_raw = raw.get("worker_prompt_version")
        config = ArtexRuntimeConfig(
            base_url=self._base_url,
            artex_revision=self._revision,
            worker_prompt_variant=variant,
            worker_prompt_version=_as_int(version_raw) if version_raw is not None else None,
            traffic_capture=bool(raw.get("traffic_capture", False)),
            agent_traffic_binding=bool(raw.get("agent_traffic_binding", False)),
            llm_mode=bool(raw.get("llm_mode", False)),
            scope_targets=scope_targets,
            provenance=self._prov("observed effective config"),
            note=None if raw.get("traffic_capture") and raw.get("agent_traffic_binding")
            else "capture/binding not both on — no bound native proof is possible",
        )
        self._journal.record_event(
            "artex_runtime_config",
            payload={
                "variant": config.worker_prompt_variant.value,
                "capture_ready": config.capture_ready,
                "llm_mode": config.llm_mode,
            },
        )
        return config

    # -- lifecycle ---------------------------------------------------------
    def create_task(self, spec: TaskSpec, *, deployment_id: str | None = None) -> ArtexTaskRef:
        """Create a version-bound ARTEX task after fencing its target (§8.1)."""
        try:
            host = self._scope.check(spec.target)
        except ScopeError as exc:
            raise ArtexError(f"refusing to create a task against an out-of-scope target: {exc}") \
                from exc
        intent = self._journal.record_intent(
            "artex_create_task",
            payload={"target_host": host, "deployment_id": deployment_id},
            detail=spec.label or spec.goal[:120],
        )
        # ARTEX's create contract (§8.1, verified against the pin) carries the target
        # INSIDE the goal (goal-gate requires ≥80 chars naming target + success), not a
        # `target`/`scope` field. Egress scope is a SEPARATE, operator-approved step
        # (POST /api/tasks/{id}/scope), mandatory under ARTEX_SANDBOX=required.
        payload: dict[str, object] = {
            "description": spec.label or spec.goal[:120],
            "goal": spec.goal,
            "seed_first_intent": True,
            # Edge rounds always plan: ARTEX's default quiet mode parks the seed
            # intent (state=paused) until a ~10-min planner heartbeat, stalling an
            # autonomous run. False dispatches the frontier promptly (verified live).
            "plan_quiet_mode": False,
        }
        if spec.credentials_ref is not None:
            payload["credentials_ref"] = spec.credentials_ref
        if spec.timeout_s is not None:
            payload["timeout_seconds"] = spec.timeout_s
        raw = self._t.create_task(payload)
        task_id = raw.get("task_id") or raw.get("id")
        if not task_id:
            self._journal.record_result(intent.entry_id, "failed", detail="no task id returned")
            raise ArtexError("ARTEX create_task returned no task id")
        ref = ArtexTaskRef(
            task_id=str(task_id),
            artex_revision=self._revision,
            target_host=host,
            deployment_id=deployment_id,
            provenance=self._prov(),
        )
        self._register_scope(str(task_id), spec.structural_scope)
        self._journal.record_result(intent.entry_id, "ok", payload={"task_id": ref.task_id})
        return ref

    def _register_scope(self, task_id: str, hosts: tuple[str, ...]) -> None:
        """Authorize worker egress to each in-scope target (POST /api/tasks/{id}/scope).

        Required under ARTEX_SANDBOX=required: without an operator-approved scope
        entry the sandbox proxy denies the worker's egress to the candidate. Literal
        IPs are registered as a /32 CIDR; hostnames as a domain. No-op when the
        transport does not expose scope registration (offline fakes)."""
        add = getattr(self._t, "add_task_scope", None)
        if add is None:
            return
        for raw in hosts:
            value = raw.strip()
            if not value or value in ("localhost", "127.0.0.1", "::1"):
                continue  # loopback is the worker container's own, never the target
            kind = "cidr" if _looks_like_ip(value) else "domain"
            cidr = f"{value}/32" if kind == "cidr" and "/" not in value else value
            try:
                add(task_id, kind, cidr, "ARES candidate deployment (operator-approved)")
            except ArtexError as exc:
                self._journal.record_event(
                    "artex_scope_add_failed",
                    payload={"task_id": task_id, "value": cidr, "error": str(exc)[:200]},
                )

    def poll_task(self, ref: ArtexTaskRef) -> ArtexTaskStatus:
        """Read a task's current lifecycle (§8.1). Does not treat quiet as done."""
        raw = self._t.get_task(ref.task_id)
        return ArtexTaskStatus(
            task_id=ref.task_id,
            native_status=str(raw.get("status", "unknown")),
            paused=bool(raw.get("paused", False)),
            in_flight=bool(raw.get("in_flight", False)),
            end_reason=(str(raw["end_reason"]) if raw.get("end_reason") else None),
        )

    def close_task(self, ref: ArtexTaskRef, action: str = "pause") -> ArtexTaskStatus:
        """Pause/close a task via its native control (§8.1). Journaled intent→result."""
        intent = self._journal.record_intent(
            "artex_control_task", payload={"task_id": ref.task_id, "action": action}
        )
        self._t.control_task(ref.task_id, action)
        status = self.poll_task(ref)
        self._journal.record_result(
            intent.entry_id, "ok", payload={"native_status": status.native_status}
        )
        return status

    # -- imports -----------------------------------------------------------
    def import_activity(self, ref: ArtexTaskRef, since: int = 0) -> ActivityPage:
        """Import activity after ``since``, de-duplicated and ordered (§8.1).

        The returned ``next_cursor`` is recorded as a durable event only after the
        entries are in hand, so a crash mid-import re-reads rather than skips.
        """
        raw = self._t.get_activity(ref.task_id, since)
        entries: list[ActivityEntry] = []
        seen: set[int] = set()
        for row in _rows(raw, "entries"):
            seq = _as_int(row.get("seq"))
            if seq <= since or seq in seen:  # drop replays and anything already imported
                continue
            seen.add(seq)
            entries.append(
                ActivityEntry(
                    seq=seq,
                    kind=str(row.get("kind", "event")),
                    payload={k: v for k, v in row.items() if k not in ("seq", "kind")},
                )
            )
        entries.sort(key=lambda e: e.seq)
        next_cursor = max((e.seq for e in entries), default=since)
        if raw.get("next_cursor") is not None:
            next_cursor = max(next_cursor, _as_int(raw.get("next_cursor"), since))
        page_entries = tuple(entries)
        # Persist the entries durably FIRST; only then record the advanced cursor.
        # A crash before the blob is written leaves the cursor untouched, so the
        # next run re-reads from `since` rather than skipping imported work (§8.1).
        persisted: EvidenceRef | None = None
        if page_entries:
            blob = json.dumps(
                [e.model_dump(mode="json") for e in page_entries], sort_keys=True
            )
            persisted = self._evidence.put(
                blob, kind="trace", record_id=f"artex-activity-{ref.task_id}-{next_cursor}"
            )
        self._journal.record_event(
            "artex_activity_cursor",
            payload={"task_id": ref.task_id, "count": len(page_entries), "cursor": next_cursor},
            refs=(persisted,) if persisted is not None else (),
        )
        return ActivityPage(entries=page_entries, next_cursor=next_cursor, persisted=persisted)

    def import_findings(self, ref: ArtexTaskRef, *, limit: int = 200) -> tuple[FindingSummary, ...]:
        """Import every task-owned finding, paginating until a short page (§8.2)."""
        out: list[FindingSummary] = []
        page = 1
        while True:
            raw = self._t.list_findings(ref.task_id, page, limit)
            rows = _rows(raw, "findings")
            for row in rows:
                fid = row.get("finding_id") or row.get("id")
                if not fid:
                    continue
                out.append(
                    FindingSummary(
                        finding_id=str(fid),
                        task_finding_id=_opt(row, "task_finding_id"),
                        graph_node_id=_opt(row, "graph_node_id"),
                        title=str(row.get("title", "untitled")),
                        vuln_class=_opt(row, "vuln_class"),
                        severity=_opt(row, "severity"),
                        native_status=_opt(row, "status") or _opt(row, "native_status"),
                        poe_level=_opt(row, "poe_level"),
                    )
                )
            if len(rows) < limit:
                break
            page += 1
        return tuple(out)

    def import_finding_detail(self, summary: FindingSummary) -> FindingDetail:
        """Fetch a finding's detail, preserving native status and marking staleness (§8.2)."""
        raw = self._t.get_finding(summary.finding_id)
        report_stale = bool(raw.get("report_stale", False))
        missing_binding = not raw.get("evidence_version") and not raw.get("report_evidence_version")
        return FindingDetail(
            summary=summary,
            poe_level=_opt(raw, "poe_level") or summary.poe_level,
            native_status=(
                _opt(raw, "status") or _opt(raw, "native_status") or summary.native_status
            ),
            confidence_rationale=_opt(raw, "confidence_rationale"),
            counterevidence=_opt(raw, "counterevidence"),
            evidence_version=_opt(raw, "evidence_version"),
            report_evidence_version=_opt(raw, "report_evidence_version"),
            report_stale=report_stale,
            missing_binding=missing_binding,
            provenance=self._prov("imported finding detail"),
        )

    def export_report(self, ref: ArtexTaskRef) -> ReportExport:
        """Fetch and immutably store the task's Markdown report with its hash (§8.2)."""
        intent = self._journal.record_intent("artex_export_report", payload={"task": ref.task_id})
        data = self._t.get_report(ref.task_id)
        evidence_ref = self._evidence.put(
            data, kind="report", record_id=f"artex-report-{ref.task_id}"
        )
        export = ReportExport(
            task_id=ref.task_id,
            evidence_ref=evidence_ref,
            note="task report (generated on demand; preserved as imported)",
            provenance=self._prov(),
        )
        self._journal.record_result(
            intent.entry_id, "ok", refs=(evidence_ref,), payload={"sha256": evidence_ref.sha256}
        )
        return export

    def import_finding_traffic(self, finding_id: str) -> tuple[EvidenceRef, ...]:
        """Store bound request/response bodies for a finding, hashed (§8.2 step 3)."""
        raw = self._t.get_finding_traffic(finding_id)
        refs: list[EvidenceRef] = []
        for i, ex in enumerate(_rows(raw, "exchanges")):
            body = ex.get("body")
            if body is None:
                continue
            payload = body if isinstance(body, (bytes, str)) else str(body)
            refs.append(
                self._evidence.put(
                    payload, kind="request_response", record_id=f"artex-traffic-{finding_id}-{i}"
                )
            )
        return tuple(refs)

    # -- steering and retests ----------------------------------------------
    def steer(self, ref: ArtexTaskRef, brief: str, *, phase_closed: bool = False) -> ChatAck:
        """Send a reviewed briefing to the task main agent (§8.3). 202 ≠ completed."""
        if phase_closed:
            raise ArtexError("refusing to steer an assessment whose phase closure has begun")
        intent = self._journal.record_intent(
            "artex_steer", payload={"task_id": ref.task_id}, detail=brief[:200]
        )
        ack = self._t.post_chat(ref.task_id, brief)
        result = ChatAck(
            task_id=ref.task_id,
            http_status=ack.status,
            accepted=ack.status in (200, 202),
            conversation_id=_opt(ack.body, "conversation_id"),
            note="accepted, not completed; follow activity" if ack.status == 202 else None,
        )
        self._journal.record_result(
            intent.entry_id,
            "ok" if result.accepted else "refused",
            payload={"http_status": ack.status},
        )
        return result

    def chat_status(self, ref: ArtexTaskRef) -> ChatStatus:
        """Read the task main agent's chat state (§8.3). A 202 ack is not completion."""
        raw = self._t.get_chat_status(ref.task_id)
        done = bool(raw.get("turn_complete", raw.get("done", False)))
        return ChatStatus(
            task_id=ref.task_id,
            busy=bool(raw.get("busy", False)),
            turn_complete=done,
            error=_opt(raw, "error"),
        )

    def request_retest(self, finding_id: str, notes: str) -> RetestObservation:
        """Create a finding-bound native retest (§8.5). A reused result is held."""
        if len(notes) > _RETEST_NOTES_MAX:
            raise ArtexError(f"retest notes exceed the {_RETEST_NOTES_MAX}-char cap at the pin")
        intent = self._journal.record_intent("artex_retest", payload={"finding_id": finding_id})
        ack = self._t.create_retest(finding_id, notes)
        reused = ack.status == 200  # 202 creates; 200 may reuse active work (§8.1)
        obs = RetestObservation(
            finding_id=finding_id,
            retest_id=_opt(ack.body, "retest_id"),
            conversation_id=_opt(ack.body, "conversation_id"),
            native_verdict=_opt(ack.body, "verdict"),
            reused=reused,
            binding_validated=False,
            provenance=self._prov("reused active retest — binding unproven" if reused else None),
        )
        self._journal.record_result(
            intent.entry_id,
            "held" if obs.held_for_binding else "ok",
            payload={"http_status": ack.status, "reused": reused},
        )
        return obs

    def stop_retest_conversation(self, conversation_id: str) -> None:
        """Explicitly stop an independent retest conversation (§8.1 closure).

        A task pause is **not** assumed to stop a separate retest conversation, so
        closure must stop each live conversation by id. Journaled intent→result.
        """
        intent = self._journal.record_intent(
            "artex_stop_conversation", payload={"conversation_id": conversation_id}
        )
        self._t.stop_conversation(conversation_id)
        self._journal.record_result(intent.entry_id, "ok")

    def import_retests(self, finding_id: str) -> tuple[RetestObservation, ...]:
        """Import native retest records for a finding (§8.5). Native verdict preserved."""
        raw = self._t.list_retests(finding_id)
        out: list[RetestObservation] = []
        for row in _rows(raw, "retests"):
            out.append(
                RetestObservation(
                    finding_id=finding_id,
                    retest_id=_opt(row, "retest_id") or _opt(row, "id"),
                    conversation_id=_opt(row, "conversation_id"),
                    native_verdict=_opt(row, "verdict"),
                    tested_version=_opt(row, "tested_version"),
                    reused=bool(row.get("reused", False)),
                    binding_validated=bool(row.get("binding_validated", False)),
                    provenance=self._prov("imported native retest"),
                )
            )
        return tuple(out)


def _looks_like_ip(value: str) -> bool:
    """True if ``value`` is a bare IPv4/IPv6 literal (→ CIDR scope), not a hostname."""
    import ipaddress

    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _opt(d: Mapping[str, object], key: str) -> str | None:
    """A stripped string value, or None when absent/empty — never invents data."""
    value = d.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _rows(d: Mapping[str, object], key: str) -> list[Mapping[str, object]]:
    """The list of object rows under ``key``, keeping only mappings; [] otherwise."""
    value = d.get(key)
    if not isinstance(value, list):
        return []
    return [r for r in value if isinstance(r, dict)]


def _as_int(value: object, default: int = 0) -> int:
    """A best-effort int from untrusted JSON; ``default`` when it is not one."""
    if isinstance(value, bool):  # bool is an int subclass — not a real count
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value)
    return default
