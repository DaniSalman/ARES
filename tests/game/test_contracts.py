"""R01 contract invariants (handoff §2.4, §6.3, §9.3; AGENTS.md rule #2).

These tests pin the non-collapse guarantees: a planner review never confirms, a
`confirmed` verdict needs executed evidence, `verified_accepted` needs a
confirmation plus gates, and the planner's verified-only actions are refused
under the review-first profile.
"""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ares.game.contracts import (
    REVIEW_FIRST_ACTIONS,
    VERIFIED_ONLY_ACTIONS,
    Acceptance,
    AcceptanceKind,
    ActiveProfile,
    ArtexReviewDecision,
    BlueReviewDecision,
    ClaimStatus,
    Confirmation,
    ConfirmationVerdict,
    EvidenceRef,
    ExecutionEvidence,
    NativeClaim,
    PlannerAction,
    PlannerReview,
    Provenance,
    VerificationStatus,
    action_allowed,
)


def _prov(by: str = "planner") -> Provenance:
    return Provenance(recorded_by=by, recorded_at=datetime(2026, 12, 4, tzinfo=UTC))


def _ev(record_id: str = "ev-1", kind: str = "effect") -> EvidenceRef:
    return EvidenceRef(record_id=record_id, kind=kind)


def _execution() -> ExecutionEvidence:
    return ExecutionEvidence(
        effect_id="idor-read-1",
        deployment_id="D-S0",
        expected="attacker A reads victim V's private object",
        observed="200 with V's private body returned to A",
        controls=("owner-positive control returned V's body to V",),
        evidence_refs=(_ev("req-resp-1", "request_response"),),
        ran_by="trusted_runner",
        provenance=_prov("trusted_runner"),
    )


# --- Profile-gated planner actions ----------------------------------------- #
def test_verified_only_actions_refused_under_review_first():
    assert not action_allowed(ActiveProfile.REVIEW_FIRST, PlannerAction.REQUEST_CONFIRMATION)
    assert not action_allowed(ActiveProfile.REVIEW_FIRST, PlannerAction.PROPOSE_ACCEPTANCE)


def test_all_actions_allowed_under_verified():
    for action in PlannerAction:
        assert action_allowed(ActiveProfile.VERIFIED, action)


def test_review_first_actions_allowed_under_review_first():
    for action in REVIEW_FIRST_ACTIONS:
        assert action_allowed(ActiveProfile.REVIEW_FIRST, action)


def test_action_sets_partition_the_vocabulary():
    assert REVIEW_FIRST_ACTIONS.isdisjoint(VERIFIED_ONLY_ACTIONS)
    assert REVIEW_FIRST_ACTIONS | VERIFIED_ONLY_ACTIONS == set(PlannerAction)


# --- Axis 1: native label never sets verification -------------------------- #
def test_native_verified_label_does_not_set_verification():
    native = NativeClaim(
        source="artex", label="verified", poe_level="poe-2", provenance=_prov("artex")
    )
    status = ClaimStatus(native=native)
    assert status.verification_status is VerificationStatus.NOT_EVALUATED
    # native preserved verbatim
    assert status.native is not None and status.native.label == "verified"


# --- Axis 2: a review (however confident) cannot confirm ------------------- #
def test_high_confidence_review_does_not_confirm():
    review = PlannerReview(
        subject="finding",
        decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
        rationale="coherent IDOR report with a captured cross-account response",
        confidence="high",
        provenance=_prov(),
    )
    status = ClaimStatus(review=review)
    assert status.review_accepted is True
    assert status.verification_status is VerificationStatus.NOT_EVALUATED


def test_review_decision_must_match_subject():
    with pytest.raises(ValidationError):
        PlannerReview(
            subject="finding",
            decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
            rationale="wrong decision family for a finding",
            confidence="low",
            provenance=_prov(),
        )


# --- Axes 3/4: confirmation requires executed evidence --------------------- #
def test_confirmed_without_execution_is_rejected():
    with pytest.raises(ValidationError):
        Confirmation(verdict=ConfirmationVerdict.CONFIRMED, reason="looks real", provenance=_prov())


def test_confirmed_with_execution_sets_confirmed_status():
    conf = Confirmation(
        verdict=ConfirmationVerdict.CONFIRMED,
        reason="forbidden cross-principal read observed under valid controls",
        execution=_execution(),
        provenance=_prov("trusted_runner"),
    )
    assert ClaimStatus(confirmation=conf).verification_status is VerificationStatus.CONFIRMED


def test_rejected_requires_controls():
    exec_no_controls = _execution().model_copy(update={"controls": ()})
    with pytest.raises(ValidationError):
        Confirmation(
            verdict=ConfirmationVerdict.REJECTED,
            reason="no controls",
            execution=exec_no_controls,
            provenance=_prov("trusted_runner"),
        )


def test_needs_validation_needs_no_evidence():
    conf = Confirmation(
        verdict=ConfirmationVerdict.NEEDS_VALIDATION,
        reason="captured body was a login page; prerequisite missing",
        provenance=_prov("trusted_runner"),
    )
    assert conf.status is VerificationStatus.NEEDS_VALIDATION


# --- Acceptance gating ------------------------------------------------------ #
def test_review_selected_requires_a_review():
    review = PlannerReview(
        subject="blue_candidate",
        decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
        rationale="diff addresses the described root cause across the affected routes",
        confidence="medium",
        provenance=_prov(),
    )
    ok = Acceptance(
        candidate_id="C1",
        kind=AcceptanceKind.REVIEW_SELECTED,
        status=ClaimStatus(review=review),
        missing_checks=("no independent IDOR replay executed",),
        provenance=_prov("controller"),
    )
    assert ok.kind is AcceptanceKind.REVIEW_SELECTED

    with pytest.raises(ValidationError):
        Acceptance(
            candidate_id="C1",
            kind=AcceptanceKind.REVIEW_SELECTED,
            status=ClaimStatus(),  # no review
            provenance=_prov("controller"),
        )


def test_verified_accepted_cannot_come_from_a_review_only_status():
    review = PlannerReview(
        subject="blue_candidate",
        decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
        rationale="looks fixed",
        confidence="high",
        provenance=_prov(),
    )
    with pytest.raises(ValidationError):
        Acceptance(
            candidate_id="C1",
            kind=AcceptanceKind.VERIFIED_ACCEPTED,
            status=ClaimStatus(review=review),  # no confirmation
            gate_refs=(_ev("gate-1", "control"),),
            provenance=_prov("controller"),
        )


def test_verified_accepted_requires_confirmation_and_gates():
    conf = Confirmation(
        verdict=ConfirmationVerdict.CONFIRMED,
        reason="original effect absent under valid matched preconditions",
        execution=_execution(),
        provenance=_prov("trusted_runner"),
    )
    status = ClaimStatus(confirmation=conf)
    # missing gates -> rejected
    with pytest.raises(ValidationError):
        Acceptance(
            candidate_id="C2",
            kind=AcceptanceKind.VERIFIED_ACCEPTED,
            status=status,
            provenance=_prov("controller"),
        )
    # confirmed + gates -> accepted
    ok = Acceptance(
        candidate_id="C2",
        kind=AcceptanceKind.VERIFIED_ACCEPTED,
        status=status,
        gate_refs=(_ev("gate-replay", "control"),),
        provenance=_prov("controller"),
    )
    assert ok.status.verification_status is VerificationStatus.CONFIRMED
