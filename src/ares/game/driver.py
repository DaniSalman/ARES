"""The review-first campaign driver: the whole loop, wired end to end (R09, §16.1, §17.4).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

R01–R08 built the pieces — contracts, journal/budget/git, the ARTEX adapter, the
planner reviewer, the clarification controller (R05), the lossless Blue adapter
(R06), the candidate challenge controller (R07), and the cumulative campaign +
console + publication (R08). This module is the controller loop of §17.4 that
drives them for one review-first campaign, so there is a single end-to-end path a
demonstration can run (§16.1):

For each finding, in order, while the campaign permits useful work:

1. The planner reviews the finding and the controller runs bounded clarification
   (R05). A finding that is not accepted for repair (declined/held) is folded
   into the campaign ledger and the loop moves on — clarification is **not**
   compulsory when the report is already adequate.
2. On ``accept_for_blue``, the controller hands Blue a qualified brief and the
   **current accepted-source** workspace (R06). Blue's whole result is preserved
   on a candidate.
3. The candidate goes through the challenge controller (R07): the planner reviews
   the actual diff, the controller builds/serves it, runs a candidate-bound ARTEX
   challenge, and the planner reviews the result — accept → ``review_selected``
   (the working snapshot advances), ask/revise → retry, hold → hold.
4. The outcome is folded into the campaign's honest roll-up (R08). Because a
   selection advances the accepted commit, the **next** finding's Blue workspace
   is the cumulative source.

At the end the driver assembles the §14.3 campaign summary, and — only when an
operator asks — a qualified review package for draft publication (R08). Nothing
here sets the verification axis: every advance is ``review_selected``, never a
verified or secure claim. The driver proves orchestration and review behaviour
(milestone #2, §19.1), not independently verified repair.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from ares.eval.blue.protocol import BASE_TOOLS
from ares.game.blue_adapter import BlueBrief
from ares.game.campaign import CampaignSummary, budget_spend
from ares.game.contracts import CampaignPhase, Id, Label, Text, _Record
from ares.game.publication import ReviewPackage, build_review_package

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ares.eval.blue.protocol import Budget as BlueTaskBudget
    from ares.eval.blue.protocol import ProtectedPath
    from ares.game.artex_adapter import ArtexTaskRef, FindingDetail
    from ares.game.blue_adapter import BlueAdapter
    from ares.game.budget import Budget
    from ares.game.campaign import Campaign
    from ares.game.challenge import ChallengeController
    from ares.game.contracts import EvidenceRef
    from ares.game.controller import ReviewController


class CampaignStopped(RuntimeError):
    """Raised at a checkpoint when the operator has stopped the campaign."""


@runtime_checkable
class CampaignControl(Protocol):
    """A cooperative start/pause/resume/stop seam the live UI drives (§15.3, §17.4).

    The driver calls :meth:`checkpoint` at controller-owned checkpoints (between
    findings and between major steps). An implementation blocks there while the
    operator has paused, and raises :class:`CampaignStopped` when the operator has
    stopped — so pause/resume/stop address the *actual* campaign, not a browser
    animation.
    """

    def checkpoint(self, label: str) -> None: ...


class _NoControl:
    """The default: never pauses, never stops."""

    def checkpoint(self, label: str) -> None:  # noqa: D401 - trivial
        return None


@dataclass(frozen=True)
class FindingWork:
    """One finding to drive through the loop, plus the repair-brief policy text (§9.4).

    ``intended_policy`` / ``observed_violation`` / ``required_behavior`` are the
    qualified-brief fields a reviewer/operator supplies for the finding; they are
    descriptive policy, never executable instructions.
    """

    ref: ArtexTaskRef
    detail: FindingDetail
    evidence_refs: tuple[EvidenceRef, ...]
    intended_policy: str
    observed_violation: str
    required_behavior: str
    components: tuple[str, ...] = ()


class DriverDisposition(_Record):
    """What happened to one finding in the campaign (a view, not an authority)."""

    finding_id: Id
    accepted_for_blue: bool
    stage: Label  # the review decision, or the challenge stage when it went to Blue
    candidate_id: Id | None = None
    selected: bool = False
    note: Text | None = None


class CampaignReport(_Record):
    """The end-to-end result of one review-first campaign run (§16.1 step 9)."""

    dispositions: tuple[DriverDisposition, ...]
    summary: CampaignSummary


@dataclass
class _Config:
    task_budget: BlueTaskBudget
    structural_scope: tuple[str, ...]
    challenge_goal: str
    artex_clarify_allowance: int = 1
    candidate_review_allowance: int = 1
    phase: CampaignPhase = CampaignPhase.REVIEW
    protected_paths: tuple[ProtectedPath, ...] = ()
    tools: frozenset[str] = field(default_factory=lambda: BASE_TOOLS)


class CampaignDriver:
    """Drives one review-first campaign across findings (the §17.4 loop)."""

    def __init__(
        self,
        review_controller: ReviewController,
        blue_adapter: BlueAdapter,
        challenge_controller: ChallengeController,
        campaign: Campaign,
        *,
        task_budget: BlueTaskBudget,
        structural_scope: tuple[str, ...],
        challenge_goal: str,
        budgets: tuple[Budget, ...] = (),
        artex_clarify_allowance: int = 1,
        candidate_review_allowance: int = 1,
        phase: CampaignPhase = CampaignPhase.REVIEW,
        protected_paths: tuple[ProtectedPath, ...] = (),
        tools: frozenset[str] | None = None,
        control: CampaignControl | None = None,
    ) -> None:
        self._review = review_controller
        self._blue = blue_adapter
        self._challenge = challenge_controller
        self._campaign = campaign
        self._budgets = budgets
        self._control: CampaignControl = control if control is not None else _NoControl()
        self._cfg = _Config(
            task_budget=task_budget,
            structural_scope=structural_scope,
            challenge_goal=challenge_goal,
            artex_clarify_allowance=artex_clarify_allowance,
            candidate_review_allowance=candidate_review_allowance,
            phase=phase,
            protected_paths=protected_paths,
            tools=tools if tools is not None else BASE_TOOLS,
        )

    def run(self, work: Sequence[FindingWork]) -> CampaignReport:
        """Drive every finding through review → Blue → challenge → continuation."""
        dispositions: list[DriverDisposition] = []
        for fw in work:
            if not self._campaign.should_continue():
                break
            self._control.checkpoint(f"before {fw.detail.summary.finding_id}")
            self._campaign.start_round()
            dispositions.append(self._one(fw))
        summary = self._campaign.summary(budget_spend(*self._budgets))
        return CampaignReport(dispositions=tuple(dispositions), summary=summary)

    def _one(self, fw: FindingWork) -> DriverDisposition:
        finding_id = fw.detail.summary.finding_id
        # 1) Review (+ bounded clarification) the finding (R05).
        review = self._review.process_finding(
            fw.ref, fw.detail, fw.evidence_refs,
            deployment_id=fw.ref.deployment_id,
            allowance=self._cfg.artex_clarify_allowance,
            phase=self._cfg.phase,
        )
        if not review.accepted:
            # Declined/held: not sent to Blue; recorded honestly in the ledger.
            self._campaign.absorb_review(review)
            return DriverDisposition(
                finding_id=finding_id, accepted_for_blue=False,
                stage=review.decision.value, note=review.note,
            )

        # 2) Blue repairs on the CURRENT accepted source (R06).
        self._control.checkpoint(f"before blue {finding_id}")
        brief = self._brief(fw, review.review.rationale)
        candidate = self._blue.remediate(
            brief, self._campaign.blue_workspace(),
            parent_commit=self._campaign.working_commit,
            task_budget=self._cfg.task_budget,
            protected_paths=self._cfg.protected_paths,
            tools=self._cfg.tools,
        )

        # 3) Challenge + review-first continuation (R07), then fold into the ledger (R08).
        self._control.checkpoint(f"before challenge {finding_id}")
        outcome = self._challenge.run(
            candidate, original_evidence=fw.evidence_refs,
            structural_scope=self._cfg.structural_scope, goal=self._cfg.challenge_goal,
            allowance=self._cfg.candidate_review_allowance,
        )
        self._campaign.absorb_challenge(outcome)
        return DriverDisposition(
            finding_id=finding_id, accepted_for_blue=True, stage=outcome.stage.value,
            candidate_id=candidate.candidate_id, selected=outcome.selected, note=outcome.note,
        )

    def _brief(self, fw: FindingWork, rationale: str) -> BlueBrief:
        return BlueBrief(
            finding_id=fw.detail.summary.finding_id,
            intended_policy=fw.intended_policy,
            observed_violation=fw.observed_violation,
            required_behavior=fw.required_behavior,
            repair_brief=(rationale[:4096] or "repair the reviewed finding"),
            review_status="review_accepted; not independently verified",
            report_refs=fw.evidence_refs,
            components=tuple(c for c in fw.components),
        )

    def prepare_package(
        self,
        *,
        title: str,
        base: str,
        base_commit: str,
        head: str,
        head_commit: str,
        issue_ref: str | None = None,
        openspec_change: str | None = None,
        decision_refs: tuple[str, ...] = (),
        evaluator_revision: str | None = None,
        validation_policy: str = "review-first",
        original_evidence: tuple[EvidenceRef, ...] = (),
        regression_evidence: tuple[EvidenceRef, ...] = (),
    ) -> ReviewPackage:
        """Assemble the qualified review package from committed state (§15.2, §16.1 step 9).

        Preparing a package is not publishing it: :func:`ares.game.publication.
        publish_review` still requires explicit operator authorization.
        """
        summary = self._campaign.summary(budget_spend(*self._budgets))
        deployment_ids = tuple(
            r.deployment_id for r in summary.review_selected if r.deployment_id is not None
        )
        return build_review_package(
            title=title, base=base, base_commit=base_commit, head=head, head_commit=head_commit,
            summary=summary, issue_ref=issue_ref, openspec_change=openspec_change,
            decision_refs=decision_refs, deployment_ids=deployment_ids,
            evaluator_revision=evaluator_revision, validation_policy=validation_policy,
            original_evidence=original_evidence, regression_evidence=regression_evidence,
        )
