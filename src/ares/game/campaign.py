"""Cumulative rounds and the honest campaign summary (handoff R08, §13.2, §14.3).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

R07 selects a candidate as the next working snapshot (``git.accept``). R08 makes
the *campaign* explicit around that: every later Blue attempt starts from the
**current accepted source** (:meth:`Campaign.blue_workspace`, which is
``GitLayer.workspace()`` — the accepted commit), so fixes accumulate and each new
candidate is built on top of the ones already selected (§13.2 step 6).

The second job here is the **honest roll-up**. §14.3 forbids collapsing a
campaign into "secure": a final report keeps separate buckets —

* review-selected changes (and their *unresolved* verification limits), which are
  **not** verified durable fixes;
* verified durable fixes (empty under the review-first profile — nothing here
  ever sets that axis);
* residual / still-open findings, rejected candidates, held items, and any
  introduced/reopened flaws;
* the checks that failed or were never executed;
* the campaign's completion condition (an explicit stop reason) and spend.

:class:`Campaign` is a ledger and a working-source accessor, not a second
acceptance authority: the git layer stays the one source of the accepted commit,
and the journal stays the one state writer. It records what already happened; it
never promotes a review selection to a verified fix.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from ares.game.contracts import Acceptance, ArtexReviewDecision, Id, Label, Text, _Record

if TYPE_CHECKING:
    from pathlib import Path

    from ares.game.challenge import ChallengeOutcome
    from ares.game.controller import ReviewOutcome
    from ares.game.gitlayer import GitLayer
    from ares.game.journal import Journal


class StopReason(StrEnum):
    """Why a campaign stopped — always explicit, never "secure" (§14.3)."""

    PLATEAU = "plateau"  # allocated work completed with no further useful progress
    ACCEPTED_ROUND_CAP = "accepted_round_cap"
    REPAIR_ATTEMPT_CAP = "repair_attempt_cap"
    BUDGET_EXHAUSTED = "budget_exhausted"
    PROVIDER_FAILURE = "provider_failure"
    BASELINE_FAILURE = "baseline_failure"
    UNRECONCILED_OPERATIONS = "unreconciled_operations"
    OPERATOR_INTERRUPT = "operator_interrupt"


class CampaignCaps(_Record):
    """Bounds on a campaign (§14.1). Zero means unbounded for that dimension."""

    accepted_round_cap: int = Field(default=0, ge=0)  # max review-selected advances
    repair_attempt_cap: int = Field(default=0, ge=0)  # max Blue attempts per finding


class AcceptedRepair(_Record):
    """One review-selected working-source advance (§13.1) — NOT a verified fix."""

    candidate_id: Id
    finding_id: Id
    accepted_commit: Label
    deployment_id: Id | None = None
    acceptance: Acceptance


class CampaignSummary(_Record):
    """The honest, un-collapsed roll-up of a campaign (§14.3).

    The buckets are deliberately separate: a reader can never mistake a
    review-selected change for a verified durable fix, nor a held/residual item
    for a resolved one.
    """

    review_selected: tuple[AcceptedRepair, ...] = ()  # review_accepted; NOT verified
    verified_repairs: tuple[Id, ...] = ()  # empty under review-first (no execution axis set)
    residual_findings: tuple[Text, ...] = Field(default=(), max_length=500)
    rejected_candidates: tuple[Text, ...] = Field(default=(), max_length=500)
    held_items: tuple[Text, ...] = Field(default=(), max_length=500)
    introduced_or_reopened: tuple[Text, ...] = Field(default=(), max_length=500)
    unexecuted_or_failed_checks: tuple[Text, ...] = Field(default=(), max_length=500)
    rounds_run: int = Field(default=0, ge=0)
    spend: dict[str, str] = Field(default_factory=dict)
    stop_reason: StopReason | None = None
    completion_note: Text = "campaign in progress"

    @property
    def has_verified_repair(self) -> bool:
        """Always False in review-first: nothing here establishes the verified axis."""
        return bool(self.verified_repairs)


class Campaign:
    """Cumulative-round bookkeeping over the one accepted source (ledger, not authority)."""

    def __init__(
        self,
        git: GitLayer,
        journal: Journal,
        *,
        caps: CampaignCaps | None = None,
    ) -> None:
        self._git = git
        self._journal = journal
        self._caps = caps or CampaignCaps()
        self._rounds = 0
        self._attempts: dict[str, int] = {}
        self._accepted: list[AcceptedRepair] = []
        self._residual: list[str] = []
        self._rejected: list[str] = []
        self._held: list[str] = []
        self._introduced: list[str] = []
        self._checks: list[str] = []
        self._stop: StopReason | None = None

    # -- the cumulative source --------------------------------------------
    @property
    def working_commit(self) -> str:
        """The current selected source every new Blue attempt builds on (§13.2)."""
        return self._git.accepted_commit

    def blue_workspace(self) -> Path:
        """A fresh blind workspace of the CURRENT accepted source for the next attempt.

        Because the accepted commit advances whenever a candidate is
        review-selected (R07 ``git.accept``), each later Blue attempt — and each
        later candidate — starts from the cumulative source, not the base (§13.2
        step 6). Prior review-selected fixes are therefore already present.
        """
        return self._git.workspace()

    def next_attempt(self, finding_id: str) -> int:
        """The 1-based attempt number for ``finding_id`` (does not itself bound)."""
        return self._attempts.get(finding_id, 0) + 1

    def attempts_exhausted(self, finding_id: str) -> bool:
        cap = self._caps.repair_attempt_cap
        return cap > 0 and self._attempts.get(finding_id, 0) >= cap

    # -- recording committed outcomes -------------------------------------
    def start_round(self) -> int:
        self._rounds += 1
        return self._rounds

    def absorb_review(self, outcome: ReviewOutcome) -> None:
        """Fold a finding review (R05) into the ledger's residual/held buckets."""
        note = f"{outcome.finding_id}: {outcome.decision.value}"
        if outcome.note:
            note = f"{note} ({outcome.note})"
        if outcome.decision is ArtexReviewDecision.DECLINE_FOR_REPAIR:
            self._residual.append(f"{note} — declined for repair; left open"[:4096])
        elif outcome.decision is ArtexReviewDecision.HOLD:
            self._held.append(note[:4096])
        # ACCEPT_FOR_BLUE is in-progress: it is resolved by the later candidate outcome.

    def absorb_challenge(self, outcome: ChallengeOutcome) -> None:
        """Fold a candidate challenge (R07) into the right §14.3 bucket."""
        self._attempts[outcome.finding_id] = self._attempts.get(outcome.finding_id, 0) + 1
        if outcome.selected and outcome.acceptance is not None and outcome.accepted_commit:
            self._accepted.append(AcceptedRepair(
                candidate_id=outcome.candidate_id,
                finding_id=outcome.finding_id,
                accepted_commit=outcome.accepted_commit,
                deployment_id=(outcome.build.deployment.deployment_id if outcome.build else None),
                acceptance=outcome.acceptance,
            ))
            # Carry the acceptance's unexecuted checks into the campaign roll-up.
            for check in outcome.acceptance.missing_checks:
                if check not in self._checks:
                    self._checks.append(check)
            cap = self._caps.accepted_round_cap
            if cap and len(self._accepted) >= cap:
                self._stop = StopReason.ACCEPTED_ROUND_CAP
            return
        label = f"{outcome.candidate_id} ({outcome.finding_id}): {outcome.stage.value}"
        if outcome.note:
            label = f"{label} — {outcome.note}"
        label = label[:4096]
        if outcome.retry:
            self._rejected.append(label)  # a retry means this candidate was not kept
            if self.attempts_exhausted(outcome.finding_id):
                self._held.append(f"{outcome.finding_id}: repair attempts exhausted; held"[:4096])
                self._stop = self._stop or StopReason.REPAIR_ATTEMPT_CAP
        else:
            self._held.append(label)

    def record_residual(self, note: str) -> None:
        self._residual.append(note[:4096])

    def record_introduced(self, note: str) -> None:
        self._introduced.append(note[:4096])

    def record_failed_check(self, note: str) -> None:
        if note not in self._checks:
            self._checks.append(note[:4096])

    def stop(self, reason: StopReason) -> None:
        """Declare an explicit stop reason (§14.3); never implies 'secure'."""
        self._stop = reason

    # -- the honest roll-up ------------------------------------------------
    def should_continue(self) -> bool:
        return self._stop is None

    @property
    def stop_reason(self) -> StopReason | None:
        return self._stop

    def summary(self, spend: dict[str, str] | None = None) -> CampaignSummary:
        """Assemble the §14.3-separated summary of everything committed so far."""
        stop = self._stop
        if stop is None and self._rounds > 0:
            stop = StopReason.PLATEAU  # stopped without an explicit cap: declared plateau
        note = (
            f"{len(self._accepted)} review-selected change(s), none independently verified; "
            f"{len(self._residual)} residual/open, {len(self._rejected)} rejected, "
            f"{len(self._held)} held. review_selected is NOT a verified or secure claim."
        )
        return CampaignSummary(
            review_selected=tuple(self._accepted),
            verified_repairs=(),  # review-first establishes no verified repairs
            residual_findings=tuple(self._residual),
            rejected_candidates=tuple(self._rejected),
            held_items=tuple(self._held),
            introduced_or_reopened=tuple(self._introduced),
            unexecuted_or_failed_checks=tuple(self._checks),
            rounds_run=self._rounds,
            spend=dict(spend or {}),
            stop_reason=stop,
            completion_note=note[:4096],
        )


def budget_spend(*budgets: object) -> dict[str, str]:
    """A resource→committed map from one or more :class:`~ares.game.budget.Budget`.

    Kept as strings so an exact :class:`~decimal.Decimal` never becomes a lossy
    float in the summary/package; token and dollar curves stay separate (§14.1).
    """
    out: dict[str, str] = {}
    for budget in budgets:
        caps = getattr(budget, "_caps", {})
        for resource in caps:
            committed = budget.committed(resource)  # type: ignore[attr-defined]
            out[resource] = str(committed)
    return out
