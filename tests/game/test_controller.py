"""R05 controller: the model proposes, the controller executes bounded clarification."""

from __future__ import annotations

import ipaddress
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from ares.game.artex_adapter import ArtexAdapter, FindingSummary, PostAck, TaskSpec
from ares.game.budget import Budget
from ares.game.contracts import ArtexReviewDecision, BlueReviewDecision, CampaignPhase
from ares.game.controller import ReviewController
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal
from ares.game.planner import (
    CandidateReviewProposal,
    FindingReviewProposal,
    OfflineReviewModel,
    Planner,
)
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ares.game.contracts import EvidenceRef
    from ares.game.planner import CandidateReviewInputs, FindingReviewInputs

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


class WaitTransport:
    """A chat turn that is BUSY on the first poll and COMPLETE on the second, whose
    activity carries the actual answer text — so the controller must wait across
    polls and feed that content forward, not a bare count (gap 1)."""

    _ANSWER = "ANSWER: user A fetched user B's document; HTTP 200 returned the other user's data."

    def __init__(self) -> None:
        self.resolved = False
        self.status_calls = 0
        self.chat_calls = 0

    def get_config(self) -> Mapping[str, object]:
        return {}

    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        return {"task_id": "T1"}

    def get_task(self, task_id: str) -> Mapping[str, object]:
        return {"status": "running", "paused": False, "in_flight": True}

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        return {}

    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        # The worker's reply IS the answer; it is persisted as evidence by the adapter.
        return {"entries": [{"seq": since + 1, "kind": "worker", "answer": self._ANSWER}],
                "next_cursor": since + 1}

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return {"findings": []}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        if self.resolved:
            return {"status": "verified", "evidence_version": "v2",
                    "report_evidence_version": "v2"}
        return {"status": "verified"}  # missing binding until the clarification lands

    def get_report(self, task_id: str) -> bytes:
        return ("# report\n" + self._ANSWER).encode("utf-8")

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return {"exchanges": []}

    def post_chat(self, task_id: str, message: str) -> PostAck:
        self.chat_calls += 1
        self.resolved = True
        return PostAck(status=202, body={"conversation_id": "C1"})

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        self.status_calls += 1
        if self.status_calls >= 2:
            return {"turn_complete": True, "busy": False}
        return {"busy": True}  # not settled yet -> the controller must keep waiting

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return PostAck(status=202, body={})

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return {"retests": []}

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        return {}


class _ScriptedModel:
    """Asks once, then accepts — recording the evidence it was actually shown per round."""

    def __init__(self) -> None:
        self.seen: list[tuple[EvidenceRef, ...]] = []

    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        self.seen.append(inputs.evidence_refs)
        if len(self.seen) == 1:
            return FindingReviewProposal(
                decision=ArtexReviewDecision.ASK_ARTEX,
                rationale="the PoC must show a cross-user read before repair",
                confidence="medium",
                questions=("Does the PoC show user A reading user B's document?",),
            )
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale="the clarification answer confirms the cross-user read",
            confidence="high",
            cited_evidence=("artex-report-F1",),
        )

    def review_candidate(  # pragma: no cover - unused in this finding-only test
        self, inputs: CandidateReviewInputs
    ) -> CandidateReviewProposal:
        return CandidateReviewProposal(
            decision=BlueReviewDecision.HOLD, rationale="unused", confidence="low"
        )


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


# -- gap 1: the controller waits for the turn and delivers the ACTUAL answer ----
def test_clarification_waits_for_the_turn_and_feeds_the_answer_to_the_reviewer(
    tmp_path: Path,
) -> None:
    transport = WaitTransport()
    journal = Journal(tmp_path / "game.jsonl", "run1")
    adapter = ArtexAdapter(
        transport, _guard(), journal, EvidenceStore(tmp_path / "ev"),
        base_url=_BASE, artex_revision="e38f58d4",
    )
    budget = Budget({"clarifications": 5}, run_id="run1")
    model = _ScriptedModel()
    controller = ReviewController(Planner(model), adapter, journal, budget)
    ref = adapter.create_task(
        TaskSpec(target=_TARGET, goal="assess", structural_scope=("localhost",)),
        deployment_id="dep-1",
    )
    store = EvidenceStore(tmp_path / "ev")
    report = store.put("original report body", kind="report", record_id="artex-report-F1")
    detail = adapter.import_finding_detail(FindingSummary(finding_id="F1", title="idor"))

    outcome = controller.process_finding(
        ref, detail, (report,),
        deployment_id="dep-1", allowance=2, phase=CampaignPhase.REVIEW,
    )

    # Accepted only after one clarification round.
    assert outcome.accepted is True
    assert outcome.clarification_rounds == 1
    # The controller WAITED: it polled chat status past the first (busy) read.
    assert transport.status_calls >= 2
    # Two review rounds were run, and round 2 saw MORE evidence than round 1.
    assert len(model.seen) == 2
    round1_ids = {r.record_id for r in model.seen[0]}
    round2_ids = {r.record_id for r in model.seen[1]}
    assert round1_ids == {"artex-report-F1"}  # only the original, before the answer
    # The ACTUAL answer/work is delivered as fresh evidence, not a bare count.
    activity = [r for r in model.seen[1] if r.record_id.startswith("artex-activity-T1-")]
    assert activity, round2_ids
    answer_bytes = store.get(activity[0])
    assert b"user A fetched user B's document" in answer_bytes
    # A fresh report was re-imported into the package too.
    assert any(r.record_id == "artex-report-T1" for r in model.seen[1])
    # The round was journalled as a completed turn, not merely a sent question.
    rounds = [e for e in journal.entries if e.action == "clarification_round"]
    assert rounds and rounds[0].payload["turn_complete"] is True
