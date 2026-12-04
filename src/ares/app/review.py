"""Defensive Orchestrator decisions over supplied reports and trusted observations."""

from __future__ import annotations

from enum import StrEnum
from threading import Lock
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

_Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
_Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
_Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)
]


class FindingReport(BaseModel, frozen=True, extra="forbid"):
    id: _Id
    title: _Label
    component: _Label
    category: Literal["sql_injection", "ssrf", "idor", "other"] = "other"
    signal: Literal["application_error", "existing_test", "source_review", "unspecified"] = (
        "unspecified"
    )
    related_components: tuple[_Label, ...] = Field(default=(), max_length=50)
    original_check: _Id
    related_checks: tuple[_Id, ...] = Field(min_length=1, max_length=50)
    behavior_check: _Id

    @property
    def required_checks(self) -> frozenset[str]:
        return frozenset((self.original_check, *self.related_checks, self.behavior_check))

    @model_validator(mode="after")
    def _unique_checks(self) -> Self:
        if len(self.required_checks) != 2 + len(self.related_checks):
            raise ValueError("Original, related, and normal-behavior checks must be distinct")
        return self


class VerifiedObservation(BaseModel, frozen=True, extra="forbid"):
    """An operator or trusted test collector's record of an observed effect."""

    finding_id: _Id
    component: _Label
    record_id: _Id
    observed_at: AwareDatetime
    observed_effect: _Description


class RemediationReport(BaseModel, frozen=True, extra="forbid"):
    revision: _Id
    methodology: tuple[_Description, ...] = Field(min_length=1, max_length=20)
    scope: Literal["single_case", "root_cause"]
    covered_components: tuple[_Label, ...] = Field(min_length=1, max_length=51)


class RegressionCheck(BaseModel, frozen=True, extra="forbid"):
    id: _Id
    status: Literal["passed", "failed", "skipped"]
    record_id: _Id


class RegressionReport(BaseModel, frozen=True, extra="forbid"):
    revision: _Id
    checks: tuple[RegressionCheck, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _unique_checks(self) -> Self:
        if len({check.id for check in self.checks}) != len(self.checks):
            raise ValueError("Report each check once per regression report")
        return self


class ReviewPhase(StrEnum):
    NEEDS_EVIDENCE = "needs_evidence"
    AWAITING_REMEDIATION = "awaiting_remediation"
    AWAITING_REGRESSION = "awaiting_regression"
    CLOSED = "closed"


class Review(BaseModel, frozen=True):
    finding: FindingReport
    phase: ReviewPhase
    reason: str
    observation: VerifiedObservation | None = None
    remediation: RemediationReport | None = None
    regression: RegressionReport | None = None


class ReviewQueue(BaseModel, frozen=True):
    reviews: tuple[Review, ...]
    next_review_id: str | None


class ReviewConflict(ValueError):
    """The report conflicts with the current review or refers to stale work."""


class DefensiveReview:
    """In-process review intake. Callers supply observations and regression records."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._reviews: dict[str, Review] = {}
        self._seen_revisions: dict[str, set[str]] = {}

    def snapshot(self) -> ReviewQueue:
        with self._lock:
            reviews = tuple(self._reviews.values())
            next_review_id = next(
                (review.finding.id for review in reviews if review.phase is not ReviewPhase.CLOSED),
                None,
            )
            return ReviewQueue(reviews=reviews, next_review_id=next_review_id)

    def submit_finding(self, finding: FindingReport) -> Review:
        with self._lock:
            existing = self._reviews.get(finding.id)
            if existing is not None:
                if existing.finding != finding:
                    raise ReviewConflict("Finding ID already belongs to a different report")
                return existing
            review = Review(
                finding=finding,
                phase=ReviewPhase.NEEDS_EVIDENCE,
                reason="Waiting for an independently verified record of the observed effect.",
            )
            self._reviews[finding.id] = review
            self._seen_revisions[finding.id] = set()
            return review

    def _require_finding(self, finding_id: str) -> Review:
        review = self._reviews.get(finding_id)
        if review is None:
            raise ReviewConflict(f"No review exists for finding {finding_id!r}")
        return review

    def record_verified_observation(self, observation: VerifiedObservation) -> Review:
        """Record a caller-attested observation from a trusted collector or operator."""
        with self._lock:
            review = self._require_finding(observation.finding_id)
            if review.observation == observation:
                return review
            if observation.component != review.finding.component:
                raise ReviewConflict("Observation concerns a different component")
            if review.phase is not ReviewPhase.NEEDS_EVIDENCE:
                raise ReviewConflict("This finding already has a verified observation")
            review = review.model_copy(update={
                "observation": observation,
                "phase": ReviewPhase.AWAITING_REMEDIATION,
                "reason": "Observation recorded. Awaiting a remediation methodology.",
            })
            self._reviews[observation.finding_id] = review
            return review

    def submit_remediation(self, finding_id: str, report: RemediationReport) -> Review:
        with self._lock:
            review = self._require_finding(finding_id)
            if review.remediation == report:
                return review
            if review.phase in (ReviewPhase.NEEDS_EVIDENCE, ReviewPhase.CLOSED):
                raise ReviewConflict("This finding is not open for remediation review")
            if report.revision in self._seen_revisions[finding_id]:
                raise ReviewConflict("Use a new revision for a revised remediation report")

            expected = {review.finding.component, *review.finding.related_components}
            missing = expected.difference(report.covered_components)
            phase = ReviewPhase.AWAITING_REMEDIATION
            if report.scope == "single_case":
                reason = "Revision requested. Describe how the fix addresses the root cause."
            elif missing:
                components = ", ".join(sorted(missing))
                reason = f"Revision requested. Review this missing coverage: {components}."
            else:
                phase = ReviewPhase.AWAITING_REGRESSION
                reason = "Methodology covers the declared scope. Awaiting regression evidence."

            review = review.model_copy(update={
                "remediation": report, "regression": None, "phase": phase, "reason": reason,
            })
            self._seen_revisions[finding_id].add(report.revision)
            self._reviews[finding_id] = review
            return review

    def submit_regression(self, finding_id: str, report: RegressionReport) -> Review:
        with self._lock:
            review = self._require_finding(finding_id)
            if review.regression == report:
                return review
            if review.phase not in (ReviewPhase.AWAITING_REGRESSION, ReviewPhase.CLOSED):
                raise ReviewConflict("A remediation methodology must pass review first")
            if review.remediation is None or review.remediation.revision != report.revision:
                raise ReviewConflict("Regression report refers to a different patch revision")

            failed = sorted(check.id for check in report.checks if check.status == "failed")
            passed = {check.id for check in report.checks if check.status == "passed"}
            missing = review.finding.required_checks - passed
            if failed:
                phase = ReviewPhase.AWAITING_REMEDIATION
                reason = "Remediation review reopened. Failed checks: " + ", ".join(failed)
            elif missing:
                if review.phase is ReviewPhase.CLOSED:
                    raise ReviewConflict("A partial report cannot replace the recorded closure")
                phase = ReviewPhase.AWAITING_REGRESSION
                reason = "Waiting for passing results for: " + ", ".join(sorted(missing))
            else:
                phase = ReviewPhase.CLOSED
                reason = "The original, related, and normal-behavior checks all passed."

            review = review.model_copy(update={
                "regression": report, "phase": phase, "reason": reason,
            })
            self._reviews[finding_id] = review
            return review
