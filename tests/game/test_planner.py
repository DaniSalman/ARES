"""R04 planner review: grounded, bounded dispositions that never confirm."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from ares.game.artex_adapter import FindingDetail, FindingSummary
from ares.game.contracts import (
    ArtexReviewDecision,
    ClaimStatus,
    EvidenceRef,
    Provenance,
    VerificationStatus,
)
from ares.game.journal import Journal
from ares.game.planner import (
    FindingReviewInputs,
    FindingReviewProposal,
    OfflineReviewModel,
    Planner,
    fingerprint,
)

_PROV = Provenance(recorded_by="artex", recorded_at=datetime(2026, 12, 4, tzinfo=UTC))
_REPORT = EvidenceRef(record_id="artex-report-F1", kind="report")
_ASK_Q = (
    "The report lacks a current bound response for the claimed effect; "
    "attach the request/response that supports it under valid identities."
)


def _detail(
    *, stale: bool = False, missing: bool = False, status: str = "verified"
) -> FindingDetail:
    return FindingDetail(
        summary=FindingSummary(finding_id="F1", title="idor", native_status=status),
        native_status=status,
        report_stale=stale,
        missing_binding=missing,
        provenance=_PROV,
    )


def _inputs(detail: FindingDetail, *, evidence: bool = True, allowance: int = 0,
           prior: tuple[str, ...] = ()) -> FindingReviewInputs:
    return FindingReviewInputs(
        finding=detail,
        evidence_refs=(_REPORT,) if evidence else (),
        prior_questions=prior,
        clarification_allowance=allowance,
    )


def _planner() -> Planner:
    return Planner(OfflineReviewModel())


# -- the core invariant: review acceptance is not confirmation --------------
def test_accept_for_blue_is_review_accepted_not_confirmed() -> None:
    review = _planner().review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert review.accepted is True
    assert review.evidence_refs == (_REPORT,)

    status = ClaimStatus(review=review)
    assert status.review_accepted is True
    assert status.verification_status is VerificationStatus.NOT_EVALUATED  # never confirmed


# -- selective clarification ------------------------------------------------
def test_ask_artex_when_proof_is_missing_and_allowance_remains() -> None:
    review = _planner().review_finding(_inputs(_detail(missing=True), allowance=1))
    assert review.decision is ArtexReviewDecision.ASK_ARTEX
    assert review.questions and review.accepted is False


def test_ask_downgrades_to_hold_when_allowance_is_exhausted() -> None:
    review = _planner().review_finding(_inputs(_detail(missing=True), allowance=0))
    assert review.decision is ArtexReviewDecision.HOLD
    assert review.questions == ()
    assert "allowance exhausted" in review.rationale


def test_ask_downgrades_to_hold_when_the_same_question_was_asked() -> None:
    review = _planner().review_finding(
        _inputs(_detail(missing=True), allowance=3, prior=(fingerprint(_ASK_Q),))
    )
    assert review.decision is ArtexReviewDecision.HOLD
    assert "already asked" in review.rationale


def test_decline_when_no_material_supplied() -> None:
    review = _planner().review_finding(_inputs(_detail(), evidence=False))
    assert review.decision is ArtexReviewDecision.DECLINE_FOR_REPAIR
    assert review.accepted is False


# -- grounding guards -------------------------------------------------------
class _CitesUnknown:
    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale="looks solid",
            confidence="high",
            cited_evidence=("ghost-ref",),
        )


class _AcceptsWithoutCiting:
    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale="trust me",
            confidence="high",
        )


def test_citing_evidence_not_in_inputs_is_held() -> None:
    review = Planner(_CitesUnknown()).review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.HOLD
    assert review.evidence_refs == ()
    assert "not in review inputs" in review.rationale


def test_accept_without_any_citation_is_held() -> None:
    review = Planner(_AcceptsWithoutCiting()).review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.HOLD
    assert "pending grounding" in review.rationale


# -- misc -------------------------------------------------------------------
def test_fingerprint_is_case_and_space_insensitive() -> None:
    assert fingerprint("Hello   World") == fingerprint("hello world")
    assert fingerprint("a") != fingerprint("b")


def test_review_is_journaled(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    Planner(OfflineReviewModel(), journal=journal).review_finding(_inputs(_detail()))
    events = [e for e in journal.entries if e.action == "planner_review"]
    assert events and events[0].payload["decision"] == "accept_for_blue"
    assert events[0].payload["accepted"] is True
