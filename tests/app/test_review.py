from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from ares.app.review import (
    DefensiveReview,
    FindingReport,
    RegressionCheck,
    RegressionReport,
    RemediationReport,
    ReviewConflict,
    ReviewPhase,
    VerifiedObservation,
)


def _finding(identifier: str = "F-1") -> FindingReport:
    return FindingReport(
        id=identifier,
        title="Order authorization review",
        component="order handler",
        related_components=("order export",),
        original_check="original-case",
        related_checks=("export-case",),
        behavior_check="authorized-order",
    )


def _observation() -> VerifiedObservation:
    return VerifiedObservation(
        finding_id="F-1",
        component="order handler",
        record_id="observation-1",
        observed_at=datetime(2026, 12, 4, tzinfo=UTC),
        observed_effect="The recorded authorization test showed an incorrect decision.",
    )


def _methodology(revision: str = "patch-1") -> RemediationReport:
    return RemediationReport(
        revision=revision,
        methodology=("Apply centralized authorization to the order handler and export.",),
        scope="root_cause",
        covered_components=("order handler", "order export"),
    )


def _regression(revision: str = "patch-1") -> RegressionReport:
    return RegressionReport(
        revision=revision,
        checks=tuple(
            RegressionCheck(id=check, status="passed", record_id=f"record-{check}")
            for check in sorted(_finding().required_checks)
        ),
    )


def test_review_rejects_shallow_remediation_and_advances_only_after_all_checks_pass() -> None:
    workflow = DefensiveReview()
    for finding in (_finding(), _finding("F-2")):
        assert workflow.submit_finding(finding).phase is ReviewPhase.NEEDS_EVIDENCE
    with pytest.raises(ReviewConflict, match="not open"):
        workflow.submit_remediation("F-1", _methodology())
    observation = _observation()
    with pytest.raises(ReviewConflict, match="different component"):
        workflow.record_verified_observation(observation.model_copy(update={"component": "other"}))
    observed = workflow.record_verified_observation(observation)
    assert observed.phase is ReviewPhase.AWAITING_REMEDIATION

    shallow = _methodology("shallow").model_copy(update={"scope": "single_case"})
    review = workflow.submit_remediation("F-1", shallow)
    assert review.phase is ReviewPhase.AWAITING_REMEDIATION
    assert "root cause" in review.reason

    missing = _methodology("incomplete").model_copy(
        update={"covered_components": ("order handler",)},
    )
    assert "order export" in workflow.submit_remediation("F-1", missing).reason
    review = workflow.submit_remediation("F-1", _methodology())
    assert review.phase is ReviewPhase.AWAITING_REGRESSION

    report = _regression()
    partial = report.model_copy(update={"checks": report.checks[:1]})
    assert workflow.submit_regression("F-1", partial).phase is ReviewPhase.AWAITING_REGRESSION
    assert workflow.snapshot().next_review_id == "F-1"
    assert workflow.submit_regression("F-1", report).phase is ReviewPhase.CLOSED
    assert workflow.snapshot().next_review_id == "F-2"
    assert workflow.submit_finding(_finding()).phase is ReviewPhase.CLOSED
    assert workflow.record_verified_observation(_observation()).phase is ReviewPhase.CLOSED


def test_reopen_and_reject_stale_or_reused_revisions() -> None:
    workflow = DefensiveReview()
    workflow.submit_finding(_finding())
    workflow.record_verified_observation(_observation())
    workflow.submit_remediation("F-1", _methodology())
    prior = _regression()
    workflow.submit_regression("F-1", prior)
    assert workflow.snapshot().next_review_id is None
    failing = prior.checks[0].model_copy(update={"status": "failed"})
    failure = prior.model_copy(update={"checks": (failing, *prior.checks[1:])})
    assert workflow.submit_regression("F-1", failure).phase is ReviewPhase.AWAITING_REMEDIATION
    assert workflow.snapshot().next_review_id == "F-1"
    assert workflow.submit_regression("F-1", failure) == workflow.snapshot().reviews[0]
    changed = _methodology().model_copy(update={"methodology": ("new",)})
    with pytest.raises(ReviewConflict, match="new revision"):
        workflow.submit_remediation("F-1", changed)
    workflow.submit_remediation("F-1", _methodology("patch-2"))
    with pytest.raises(ReviewConflict, match="different patch revision"):
        workflow.submit_regression("F-1", prior)
    assert workflow.submit_regression("F-1", _regression("patch-2")).phase is ReviewPhase.CLOSED


def test_report_models_reject_invalid_evidence_and_duplicate_checks() -> None:
    with pytest.raises(ValidationError, match="observed_effect"):
        VerifiedObservation.model_validate({**_observation().model_dump(), "observed_effect": "  "})
    with pytest.raises(ValidationError, match="must be distinct"):
        FindingReport.model_validate({
            **_finding().model_dump(), "related_checks": ("original-case",),
        })
    check = _regression().checks[0]
    with pytest.raises(ValidationError, match="each check once"):
        RegressionReport(revision="patch-1", checks=(check, check))
