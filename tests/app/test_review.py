from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from itertools import product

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



def test_unknown_finding_does_not_mutate_review_state() -> None:
    workflow = DefensiveReview()
    workflow.submit_finding(_finding("F-2"))
    initial = workflow.snapshot()
    with pytest.raises(ReviewConflict, match="No review exists for finding 'F-1'"):
        workflow.record_verified_observation(_observation())
    with pytest.raises(ReviewConflict, match="No review exists for finding 'F-1'"):
        workflow.submit_remediation("F-1", _methodology())
    with pytest.raises(ReviewConflict, match="No review exists for finding 'F-1'"):
        workflow.submit_regression("F-1", _regression())
    assert workflow.snapshot() == initial


@pytest.mark.parametrize(
    ("original", "related", "baseline"),
    list(product(("omitted", "passed", "failed", "skipped"), repeat=3)),
)
def test_closure_requires_all_three_categories_to_pass(
    original: str, related: str, baseline: str,
) -> None:
    workflow = DefensiveReview()
    finding = _finding()
    workflow.submit_finding(finding)
    workflow.record_verified_observation(_observation())
    workflow.submit_remediation(finding.id, _methodology())
    statuses = {
        finding.original_check: original,
        finding.related_checks[0]: related,
        finding.behavior_check: baseline,
    }
    checks = [
        RegressionCheck.model_validate({
            "id": name, "status": status, "record_id": f"record-{name}",
        })
        for name, status in statuses.items()
        if status != "omitted"
    ]
    # This passing auxiliary result exercises reports with no required results.
    checks.append(RegressionCheck(id="auxiliary", status="passed", record_id="auxiliary-record"))
    result = workflow.submit_regression(
        finding.id, RegressionReport(revision="patch-1", checks=tuple(checks)),
    )
    if "failed" in statuses.values():
        assert result.phase is ReviewPhase.AWAITING_REMEDIATION
    elif all(status == "passed" for status in statuses.values()):
        assert result.phase is ReviewPhase.CLOSED
        assert workflow.snapshot().next_review_id is None
    else:
        assert result.phase is ReviewPhase.AWAITING_REGRESSION
        assert workflow.snapshot().next_review_id == finding.id


def test_concurrent_observation_and_regression_retries_are_idempotent() -> None:
    workflow = DefensiveReview()
    finding = _finding()
    with ThreadPoolExecutor(max_workers=8) as pool:
        registrations = list(pool.map(workflow.submit_finding, [finding] * 24))
        observations = list(pool.map(workflow.record_verified_observation, [_observation()] * 24))
        assert all(result == registrations[0] for result in registrations)
        assert all(result == observations[0] for result in observations)
        assert len(workflow.snapshot().reviews) == 1

        remediation = _methodology()
        methodologies = list(pool.map(
            lambda _: workflow.submit_remediation(finding.id, remediation), range(24),
        ))
        assert all(result == methodologies[0] for result in methodologies)

        passing = _regression()
        closures = list(pool.map(lambda _: workflow.submit_regression(finding.id, passing),
                                 range(24)))
        assert all(result.phase is ReviewPhase.CLOSED for result in closures)
        assert workflow.snapshot().next_review_id is None


def test_partial_regression_cannot_replace_an_existing_closure() -> None:
    workflow = DefensiveReview()
    finding = _finding()
    workflow.submit_finding(finding)
    workflow.record_verified_observation(_observation())
    workflow.submit_remediation(finding.id, _methodology())
    complete = _regression()
    closed = workflow.submit_regression(finding.id, complete)
    with pytest.raises(ReviewConflict, match="partial report cannot replace"):
        workflow.submit_regression(
            finding.id, RegressionReport(revision="patch-1", checks=complete.checks[:1]),
        )
    assert workflow.snapshot().reviews == (closed,)
