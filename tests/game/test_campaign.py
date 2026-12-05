"""R08 campaign: cumulative source + the honest, un-collapsed §14.3 roll-up."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

from ares.game.budget import Budget
from ares.game.campaign import Campaign, CampaignCaps, StopReason, budget_spend
from ares.game.challenge import ChallengeOutcome, ChallengeStage
from ares.game.contracts import (
    Acceptance,
    AcceptanceKind,
    ArtexReviewDecision,
    BlueReviewDecision,
    ClaimStatus,
    PlannerReview,
    Provenance,
    VerificationStatus,
)
from ares.game.controller import ReviewOutcome
from ares.game.gitlayer import GitLayer
from ares.game.journal import Journal

_ID = ("-c", "user.name=t", "-c", "user.email=t@localhost")


def _run(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True,  # noqa: S607
    )
    return done.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "app"
    repo.mkdir()
    _run(repo, "init", "-q", "-b", "main")
    (repo / "app.py").write_text("x = 1\n")
    _run(repo, "add", "-A")
    _run(repo, *_ID, "commit", "-q", "-m", "base")
    return repo


def _camp(tmp_path: Path, caps: CampaignCaps | None = None) -> tuple[Campaign, GitLayer]:
    git = GitLayer(_repo(tmp_path), tmp_path / "run", "run1")
    git.start()
    journal = Journal(tmp_path / "game.jsonl", "run1")
    return Campaign(git, journal, caps=caps), git


def _prov() -> Provenance:
    return Provenance(recorded_by="planner", recorded_at=datetime.now(UTC))


def _candidate_review(decision: BlueReviewDecision) -> PlannerReview:
    return PlannerReview(subject="blue_candidate", decision=decision, rationale="r",
                         confidence="medium", provenance=_prov())


def _selected(cid: str, fid: str = "F1", commit: str | None = None,
              checks: tuple[str, ...] = ("§11.2 gate matrix not run",)) -> ChallengeOutcome:
    commit = commit or ("a" * 40)
    review = _candidate_review(BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE)
    acc = Acceptance(candidate_id=cid, kind=AcceptanceKind.REVIEW_SELECTED,
                     status=ClaimStatus(review=review), missing_checks=checks, provenance=_prov())
    return ChallengeOutcome(
        candidate_id=cid, finding_id=fid, stage=ChallengeStage.SELECTED,
        decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE, selected=True, retry=False,
        pre_review=review, post_review=review, acceptance=acc, accepted_commit=commit,
        note="review-selected",
    )


def _retry(cid: str, fid: str = "F1") -> ChallengeOutcome:
    return ChallengeOutcome(
        candidate_id=cid, finding_id=fid, stage=ChallengeStage.RETRY,
        decision=BlueReviewDecision.REVISE_BLUE, selected=False, retry=True,
        pre_review=_candidate_review(BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE),
        post_review=_candidate_review(BlueReviewDecision.REVISE_BLUE),
        note="still bypassed on preview route",
    )


def _declined(fid: str = "F2") -> ReviewOutcome:
    return ReviewOutcome(
        finding_id=fid, decision=ArtexReviewDecision.DECLINE_FOR_REPAIR, accepted=False,
        clarification_rounds=0,
        review=PlannerReview(subject="finding", decision=ArtexReviewDecision.DECLINE_FOR_REPAIR,
                             rationale="not actionable as a repair", confidence="low",
                             provenance=_prov()),
    )


# -- the honest roll-up -----------------------------------------------------
def test_summary_keeps_the_buckets_separate_and_claims_no_verified_repair(tmp_path: Path) -> None:
    camp, _git = _camp(tmp_path)
    camp.start_round()
    camp.absorb_challenge(_selected("cand-aaaaaaaa-bbbbbbbb"))
    camp.absorb_challenge(_retry("cand-cccccccc-dddddddd", fid="F3"))
    camp.absorb_review(_declined("F2"))

    s = camp.summary(spend={"blue_tokens": "1500"})
    # A review selection is recorded, but it is NOT a verified repair.
    assert len(s.review_selected) == 1
    assert s.verified_repairs == ()
    assert s.has_verified_repair is False
    sel = s.review_selected[0]
    assert sel.acceptance.kind is AcceptanceKind.REVIEW_SELECTED
    assert sel.acceptance.status.verification_status is VerificationStatus.NOT_EVALUATED
    # The other buckets stay distinct.
    assert len(s.rejected_candidates) == 1  # the retried candidate
    assert len(s.residual_findings) == 1  # the declined finding
    assert any("gate matrix" in c for c in s.unexecuted_or_failed_checks)
    assert "NOT a verified or secure claim" in s.completion_note
    assert s.spend == {"blue_tokens": "1500"}


def test_accepted_round_cap_stops_the_campaign(tmp_path: Path) -> None:
    camp, _git = _camp(tmp_path, caps=CampaignCaps(accepted_round_cap=1))
    camp.start_round()
    assert camp.should_continue() is True
    camp.absorb_challenge(_selected("cand-eeeeeeee-ffffffff"))
    assert camp.should_continue() is False
    assert camp.stop_reason is StopReason.ACCEPTED_ROUND_CAP


def test_repair_attempt_cap_holds_the_finding(tmp_path: Path) -> None:
    camp, _git = _camp(tmp_path, caps=CampaignCaps(repair_attempt_cap=1))
    camp.start_round()
    camp.absorb_challenge(_retry("cand-11111111-22222222", fid="F7"))
    assert camp.attempts_exhausted("F7") is True
    s = camp.summary()
    assert any("attempts exhausted" in h for h in s.held_items)
    assert camp.stop_reason is StopReason.REPAIR_ATTEMPT_CAP


def test_plateau_is_the_default_stop_when_no_cap_is_hit(tmp_path: Path) -> None:
    camp, _git = _camp(tmp_path)
    camp.start_round()
    camp.absorb_challenge(_selected("cand-aaaaaaaa-00000000"))
    assert camp.summary().stop_reason is StopReason.PLATEAU


# -- cumulative source ------------------------------------------------------
def test_blue_workspace_tracks_the_current_accepted_source(tmp_path: Path) -> None:
    camp, git = _camp(tmp_path)
    # Simulate an R07 review-selection: a candidate commit becomes the accepted source.
    (git.worktree / "app.py").write_text("x = 2  # ownership check\n")
    commit = git.commit_candidate("ares(candidate): fix")
    git.accept(commit)

    ws = camp.blue_workspace()
    assert (ws / "app.py").read_text() == "x = 2  # ownership check\n"  # the fix is present
    assert camp.working_commit == git.accepted_commit == commit


# -- spend ------------------------------------------------------------------
def test_budget_spend_reports_each_resource_as_an_exact_string(tmp_path: Path) -> None:
    budget = Budget({"blue_tokens": 10_000, "candidate_builds": 5}, run_id="run1")
    r = budget.reserve("blue_tokens", 1234, "x")
    budget.settle(r.reservation_id, 1234)
    spend = budget_spend(budget)
    assert spend["blue_tokens"] == "1234"
    assert spend["candidate_builds"] == "0"
