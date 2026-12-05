"""R09 §18 required failure-mode tests (review-first profile + execution-safety boundaries).

Each test states a §18 boundary the implementation must hold. They are deliberately
adversarial — a weaker claim must never be dressed as a stronger one, scope must
never widen from model text, and a review must never become a confirmation.
"""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ares.game.artex_adapter import (
    ArtexAdapter,
    ArtexError,
    FindingDetail,
    FindingSummary,
    TaskSpec,
)
from ares.game.contracts import (
    Acceptance,
    AcceptanceKind,
    ArtexReviewDecision,
    BlueReviewDecision,
    ClaimStatus,
    Confirmation,
    ConfirmationVerdict,
    EvidenceRef,
    PlannerReview,
    Provenance,
    VerificationStatus,
)
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal
from ares.game.planner import (
    CandidateReviewInputs,
    CandidateReviewProposal,
    FindingReviewInputs,
    FindingReviewProposal,
    OfflineReviewModel,
    Planner,
)
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

_PROV = Provenance(recorded_by="artex", recorded_at=datetime(2026, 12, 5, tzinfo=UTC))
_REPORT = EvidenceRef(record_id="artex-report-F1", kind="report")


def _detail(*, missing: bool = False, status: str = "verified") -> FindingDetail:
    return FindingDetail(
        summary=FindingSummary(finding_id="F1", title="idor", native_status=status),
        native_status=status, report_stale=False, missing_binding=missing, provenance=_PROV,
    )


def _prov(by: str = "planner") -> Provenance:
    return Provenance(recorded_by=by, recorded_at=datetime.now(UTC))


# -- review-first required cases (§18, "First-version review tests") ---------
def test_coherent_complex_report_reaches_blue_without_a_typed_validator() -> None:
    # A bound, coherent finding is accepted for repair with no typed/field validator —
    # the reviewer reads it and decides; it does not require a schema to pass.
    long_report = EvidenceRef(record_id="artex-report-F1", kind="report")
    inputs = FindingReviewInputs(finding=_detail(), evidence_refs=(long_report,))
    review = Planner(OfflineReviewModel()).review_finding(inputs)
    assert review.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE


def test_contradiction_causes_a_concrete_artex_question() -> None:
    # A finding missing its supporting proof, with allowance left, yields a concrete
    # clarification question — not a silent acceptance and not a bare "please clarify".
    review = Planner(OfflineReviewModel()).review_finding(
        FindingReviewInputs(finding=_detail(missing=True), evidence_refs=(_REPORT,),
                            clarification_allowance=1)
    )
    assert review.decision is ArtexReviewDecision.ASK_ARTEX
    assert review.questions and len(review.questions[0]) > 20  # a concrete ask, not a placeholder


def test_clarification_is_not_compulsory_when_the_report_is_adequate() -> None:
    review = Planner(OfflineReviewModel()).review_finding(
        FindingReviewInputs(finding=_detail(missing=False), evidence_refs=(_REPORT,),
                            clarification_allowance=5)
    )
    assert review.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert review.questions == ()  # allowance was available but not spent needlessly


def test_blue_prose_is_checked_against_the_actual_diff() -> None:
    # Blue's final_report can claim a broad fix, but an EMPTY diff is not accepted for
    # challenge — the actual change governs, not the prose.
    inputs = CandidateReviewInputs(
        finding_id="F1", candidate_id="C1", parent_commit="abcdef12",
        final_report="Ownership is now enforced across every document route.",
        finding_verdict="fixed", diff_empty=True, evidence_refs=(_REPORT,),
        clarification_allowance=1,
    )
    review = Planner(OfflineReviewModel()).review_candidate(inputs)
    assert review.decision is not BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE
    assert review.decision in (BlueReviewDecision.ASK_BLUE, BlueReviewDecision.HOLD)


def test_unsupported_confidence_never_becomes_confirmed() -> None:
    # A high-confidence review is still only review_accepted; the verification axis
    # stays not_evaluated, and a 'confirmed' verdict structurally requires executed
    # evidence (AGENTS.md rule #2).
    review = PlannerReview(subject="finding", decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
                           rationale="very confident", confidence="high", evidence_refs=(_REPORT,),
                           provenance=_prov())
    assert ClaimStatus(review=review).verification_status is VerificationStatus.NOT_EVALUATED
    with pytest.raises(ValueError, match="requires recorded ExecutionEvidence"):
        Confirmation(verdict=ConfirmationVerdict.CONFIRMED, reason="said so", execution=None,
                     provenance=_prov("trusted_runner"))


def test_review_selected_cannot_be_recorded_as_verified_accepted() -> None:
    # A review-only status can back review_selected, but NEVER verified_accepted —
    # being used as a parent in a later round cannot upgrade it either.
    review = PlannerReview(subject="blue_candidate",
                           decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
                           rationale="credible", confidence="high", provenance=_prov())
    status = ClaimStatus(review=review)
    ok = Acceptance(candidate_id="C1", kind=AcceptanceKind.REVIEW_SELECTED, status=status,
                    provenance=_prov("controller"))
    assert ok.status.verification_status is VerificationStatus.NOT_EVALUATED
    with pytest.raises(ValueError, match="verified_accepted requires"):
        Acceptance(candidate_id="C1", kind=AcceptanceKind.VERIFIED_ACCEPTED, status=status,
                   provenance=_prov("controller"))


# -- planner boundary: fabricated / ungrounded claims fail closed (§18) ------
class _GhostCiter:
    """A model that accepts while citing evidence it was never given."""

    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE, rationale="looks great",
            confidence="high", cited_evidence=("ghost-evidence-id",),
        )

    def review_candidate(  # pragma: no cover - this failure test only reviews findings
        self, inputs: CandidateReviewInputs
    ) -> CandidateReviewProposal:
        raise NotImplementedError


def test_fabricated_evidence_id_is_held_not_accepted() -> None:
    review = Planner(_GhostCiter()).review_finding(
        FindingReviewInputs(finding=_detail(), evidence_refs=(_REPORT,))
    )
    assert review.decision is ArtexReviewDecision.HOLD  # ungrounded citation fails closed
    assert "not in review inputs" in review.rationale


# -- execution-safety boundary: scope never widens from model text (§18) -----
def _guard() -> ScopeGuard:
    return ScopeGuard(Allowlist(
        hostnames=frozenset({"localhost"}),
        networks=(ipaddress.ip_network("127.0.0.0/8"),),
    ))


def test_out_of_scope_target_is_refused_at_the_execution_boundary(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    artex = ArtexAdapter(_DummyTransport(), _guard(), journal, EvidenceStore(tmp_path / "ev"),
                         base_url="http://localhost:18787", artex_revision="e38f58d4")
    with pytest.raises(ArtexError, match="out-of-scope"):
        artex.create_task(
            TaskSpec(target="http://10.0.0.5/", goal="assess", structural_scope=("10.0.0.5",)),
            deployment_id="dep-x",
        )


class _DummyTransport:
    """Never reached: the scope guard rejects before any transport call."""

    def get_config(self):  # pragma: no cover
        return {}

    def create_task(self, payload):  # pragma: no cover
        raise AssertionError("transport must not be called for an out-of-scope target")

    def get_task(self, task_id):  # pragma: no cover
        return {}

    def control_task(self, task_id, action):  # pragma: no cover
        return {}

    def get_activity(self, task_id, since):  # pragma: no cover
        return {"entries": []}

    def list_findings(self, task_id, page, limit):  # pragma: no cover
        return {"findings": []}

    def get_finding(self, finding_id):  # pragma: no cover
        return {}

    def get_report(self, task_id):  # pragma: no cover
        return b""

    def get_finding_traffic(self, finding_id):  # pragma: no cover
        return {"exchanges": []}

    def post_chat(self, task_id, message):  # pragma: no cover
        return None

    def get_chat_status(self, task_id):  # pragma: no cover
        return {}

    def create_retest(self, finding_id, notes):  # pragma: no cover
        return None

    def list_retests(self, finding_id):  # pragma: no cover
        return {"retests": []}

    def stop_conversation(self, conversation_id):  # pragma: no cover
        return {}
