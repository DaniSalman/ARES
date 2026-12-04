"""R05 controller: the model proposes, the controller executes bounded clarification."""

from __future__ import annotations

import ipaddress
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from ares.game.artex_adapter import ArtexAdapter, FindingSummary, PostAck, TaskSpec
from ares.game.budget import Budget
from ares.game.contracts import ArtexReviewDecision, CampaignPhase
from ares.game.controller import ReviewController
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal
from ares.game.planner import OfflineReviewModel, Planner
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping

_BASE = "http://localhost:18787"
_TARGET = "http://localhost:3000"


class ClariTransport:
    """A transport whose finding becomes bound (reviewable) after a clarification."""

    def __init__(
        self, *, missing_first: bool = True, resolve_on_chat: bool = True,
        paused: bool = False, complete: bool = False,
    ) -> None:
        self.resolved = not missing_first
        self.resolve_on_chat = resolve_on_chat
        self.paused = paused
        self.complete = complete
        self.chat_calls = 0

    def get_config(self) -> Mapping[str, object]:
        return {}

    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        return {"task_id": "T1"}

    def get_task(self, task_id: str) -> Mapping[str, object]:
        if self.complete:
            return {"status": "done", "in_flight": False, "end_reason": "completed"}
        return {"status": "paused" if self.paused else "running",
                "paused": self.paused, "in_flight": not self.paused}

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        return {}

    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        return {"entries": [{"seq": since + 1, "kind": "worker"}], "next_cursor": since + 1}

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return {"findings": []}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        if self.resolved:
            return {"status": "verified", "evidence_version": "v1",
                    "report_evidence_version": "v1"}
        return {"status": "verified"}  # no evidence versions -> missing_binding True

    def get_report(self, task_id: str) -> bytes:
        return b"# report"

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return {"exchanges": []}

    def post_chat(self, task_id: str, message: str) -> PostAck:
        self.chat_calls += 1
        if self.resolve_on_chat:
            self.resolved = True
        return PostAck(status=202, body={"conversation_id": "C1"})

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        return {}

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return PostAck(status=202, body={})

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return {"retests": []}

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        return {}


def _guard() -> ScopeGuard:
    return ScopeGuard(Allowlist(
        hostnames=frozenset({"localhost"}),
        networks=(ipaddress.ip_network("127.0.0.0/8"),),
    ))


def _harness(tmp_path: Path, transport: ClariTransport, *, clar_cap: int = 5):
    journal = Journal(tmp_path / "game.jsonl", "run1")
    adapter = ArtexAdapter(
        transport, _guard(), journal, EvidenceStore(tmp_path / "ev"),
        base_url=_BASE, artex_revision="e38f58d4",
    )
    budget = Budget({"clarifications": clar_cap}, run_id="run1")
    controller = ReviewController(Planner(OfflineReviewModel()), adapter, journal, budget)
    ref = adapter.create_task(
        TaskSpec(target=_TARGET, goal="assess", structural_scope=("localhost",)),
        deployment_id="dep-1",
    )
    store = EvidenceStore(tmp_path / "ev")
    report = store.put("report body", kind="report", record_id="artex-report-F1")
    detail = adapter.import_finding_detail(FindingSummary(finding_id="F1", title="idor"))
    return controller, adapter, ref, detail, (report,), budget, transport


def _process(harness, *, deployment_id: str = "dep-1", allowance: int = 2,
             phase: CampaignPhase = CampaignPhase.REVIEW):
    controller, _adapter, ref, detail, refs, _budget, _t = harness
    return controller.process_finding(
        ref, detail, refs, deployment_id=deployment_id, allowance=allowance, phase=phase
    )


# -- the core property: the model never acts; the controller does -----------
def test_accept_needs_no_clarification_and_no_steer(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=False))
    outcome = _process(h)
    assert outcome.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert outcome.accepted is True
    assert outcome.clarification_rounds == 0
    assert h[6].chat_calls == 0  # the planner has no adapter; nothing was steered


def test_clarify_then_accept(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True, resolve_on_chat=True))
    outcome = _process(h, allowance=2)
    assert outcome.accepted is True
    assert outcome.clarification_rounds == 1
    assert h[6].chat_calls == 1
    assert h[5].committed("clarifications") == Decimal(1)  # reserved then settled


def test_bounded_by_allowance_settles_as_hold(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True, resolve_on_chat=False))
    outcome = _process(h, allowance=1)
    assert outcome.decision is ArtexReviewDecision.HOLD
    assert outcome.accepted is False
    assert h[6].chat_calls == 1  # one clarification sent, then allowance ran out


def test_budget_exhaustion_holds_without_steering(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True), clar_cap=0)
    outcome = _process(h)
    assert outcome.decision is ArtexReviewDecision.HOLD
    assert "budget" in (outcome.note or "")
    assert h[6].chat_calls == 0


def test_deployment_mismatch_blocks_steering(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True))
    outcome = _process(h, deployment_id="dep-2")  # ref is bound to dep-1
    assert outcome.decision is ArtexReviewDecision.HOLD
    assert "deployment binding" in (outcome.note or "")
    assert h[6].chat_calls == 0


def test_stopped_phase_is_not_steerable(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True))
    outcome = _process(h, phase=CampaignPhase.STOPPED)
    assert outcome.decision is ArtexReviewDecision.HOLD
    assert h[6].chat_calls == 0


def test_paused_task_is_not_steerable(tmp_path: Path) -> None:
    h = _harness(tmp_path, ClariTransport(missing_first=True, paused=True))
    outcome = _process(h)
    assert outcome.decision is ArtexReviewDecision.HOLD
    assert "not steerable" in (outcome.note or "")
    assert h[6].chat_calls == 0
