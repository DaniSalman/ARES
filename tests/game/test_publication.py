"""R08 publication: the review package, honest labelling, draft-first publishing."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ares.app.pull_requests import ReviewSelection
from ares.game.campaign import AcceptedRepair, CampaignSummary, StopReason
from ares.game.contracts import (
    Acceptance,
    AcceptanceKind,
    BlueReviewDecision,
    ClaimStatus,
    PlannerReview,
    Provenance,
)
from ares.game.publication import (
    PublicationError,
    build_review_package,
    publish_review,
    scan_for_secrets,
)

_BASE_SHA = "a" * 40
_HEAD_SHA = "b" * 40


def _prov() -> Provenance:
    return Provenance(recorded_by="controller", recorded_at=datetime.now(UTC))


def _repair() -> AcceptedRepair:
    review = PlannerReview(subject="blue_candidate",
                           decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
                           rationale="credible after challenge", confidence="high",
                           provenance=_prov())
    acc = Acceptance(candidate_id="cand-abcdef12-34567890", kind=AcceptanceKind.REVIEW_SELECTED,
                     status=ClaimStatus(review=review),
                     missing_checks=("§11.2 gate matrix not run",), provenance=_prov())
    return AcceptedRepair(candidate_id="cand-abcdef12-34567890", finding_id="F1",
                          accepted_commit=_HEAD_SHA, deployment_id="dep-abcdef123456-0a1b2c3d",
                          acceptance=acc)


def _summary(
    *, residual: tuple[str, ...] = ("F2: declined for repair; left open",)
) -> CampaignSummary:
    return CampaignSummary(
        review_selected=(_repair(),),
        residual_findings=residual,
        rejected_candidates=("cand-x (F3): retry — still bypassed",),
        held_items=(),
        unexecuted_or_failed_checks=("§11.2 gate matrix not run",
                                     "no independent confirmation — verification not_evaluated"),
        rounds_run=2,
        spend={"blue_tokens": "1500", "candidate_builds": "1"},
        stop_reason=StopReason.PLATEAU,
        completion_note="1 review-selected change, none verified. NOT a verified or secure claim.",
    )


class FakePublisher:
    def __init__(self, selection: ReviewSelection) -> None:
        self.selection = selection
        self.calls: list[dict[str, object]] = []

    def publish(self, title: str, body: str = "", *, draft: bool = False) -> object:
        self.calls.append({"title": title, "body": body, "draft": draft})
        return {"url": "https://github.com/x/y/pull/1", "draft": draft}


def _package(summary: CampaignSummary | None = None):
    return build_review_package(
        title="ARES review-first selection for F1",
        base="main", base_commit=_BASE_SHA, head="main-ARES", head_commit=_HEAD_SHA,
        summary=summary or _summary(),
        issue_ref="#42", openspec_change="add-adversarial-repair-loop",
        decision_refs=("ADR-0022",), deployment_ids=("dep-abcdef123456-0a1b2c3d",),
        evaluator_revision="e38f58d4", validation_policy="review-first",
    )


def _selection() -> ReviewSelection:
    return ReviewSelection(base="main", base_commit=_BASE_SHA, head="main-ARES",
                           head_commit=_HEAD_SHA)


# -- the package states the limits plainly ----------------------------------
def test_package_body_states_unverified_and_the_unexecuted_checks(tmp_path: object) -> None:
    pkg = _package()
    body = pkg.render_body()
    assert pkg.unverified is True
    assert "NOT independently verified" in body
    assert "Review-selected changes" in body and "cand-abcdef12-34567890" in body
    assert "Independently verified durable fixes\n- none" in body  # nothing verified
    assert "§11.2 gate matrix not run" in body
    assert "Closes #42" in body
    assert "add-adversarial-repair-loop" in body
    assert "ADR-0022" in body
    assert "blue_tokens: 1500" in body
    assert "Stop reason: plateau" in body
    assert pkg.selection() == _selection()


def test_package_scans_for_secrets_and_blocks_a_leak(tmp_path: object) -> None:
    leaked = _summary(residual=("left a key AKIAIOSFODNN7EXAMPLE in the note",))
    pkg = _package(leaked)
    assert pkg.secret_scan_ok is False
    pub = FakePublisher(_selection())
    with pytest.raises(PublicationError, match="secret"):
        publish_review(pkg, pub, authorized=True)
    assert pub.calls == []  # nothing was published


def test_scan_for_secrets_names_shapes_without_leaking_values() -> None:
    hits = scan_for_secrets("token=ABCDEFGHIJKLMNOP1234 and AKIAIOSFODNN7EXAMPLE")
    assert "aws_access_key_id" in hits
    assert "assigned_secret" in hits


# -- publishing is explicit, draft-first, and never a merge -----------------
def test_publish_requires_explicit_authorization(tmp_path: object) -> None:
    pkg = _package()
    pub = FakePublisher(_selection())
    with pytest.raises(PublicationError, match="authorized"):
        publish_review(pkg, pub, authorized=False)
    assert pub.calls == []


def test_authorized_publish_opens_a_draft_with_the_review_body(tmp_path: object) -> None:
    pkg = _package()
    pub = FakePublisher(_selection())
    result = publish_review(pkg, pub, authorized=True)
    assert len(pub.calls) == 1
    call = pub.calls[0]
    assert call["draft"] is True  # review-first publishes as a DRAFT
    assert call["title"] == "ARES review-first selection for F1"
    assert "NOT independently verified" in str(call["body"])
    assert result == {"url": "https://github.com/x/y/pull/1", "draft": True}


def test_publish_refuses_a_publisher_bound_to_a_different_selection(tmp_path: object) -> None:
    pkg = _package()
    wrong = FakePublisher(ReviewSelection(base="main", base_commit=_BASE_SHA,
                                          head="other", head_commit="c" * 40))
    with pytest.raises(PublicationError, match="different selection"):
        publish_review(pkg, wrong, authorized=True)
    assert wrong.calls == []
