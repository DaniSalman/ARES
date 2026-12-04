"""The single execution controller: the model proposes, the controller acts (R05).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md`` (§5.1, §5.3,
§8.3, §9.6).

The planner is a *reviewer*: it reads evidence and returns a structured
:class:`~ares.game.contracts.PlannerReview`. It holds no adapter and can reach
nothing. **This controller is the only thing that acts on a review.** For each
decision it validates campaign/deployment version, phase, scope and allowance,
then calls the ARTEX/Blue adapters, records the actual results, and schedules the
next bounded review (§5.3 step 4). A prose decision is never an executable
instruction; the controller executes only the typed, validated action.

R05 is the ``ask_artex`` path: a targeted clarification to the task **main agent**
through the controller, after which the controller observes the answer and any
resulting work, re-imports the finding, and re-reviews — bounded by a
per-finding clarification allowance, a hard round cap, question fingerprints
(never re-ask the same thing), and the budget (reserve before, settle after).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from ares.game.budget import BudgetError
from ares.game.contracts import (
    ArtexReviewDecision,
    CampaignPhase,
    EvidenceRef,
    Id,
    PlannerReview,
    Text,
    _Record,
)
from ares.game.planner import FindingReviewInputs, fingerprint

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.game.artex_adapter import ArtexAdapter, ArtexTaskRef, FindingDetail
    from ares.game.budget import Budget
    from ares.game.journal import Journal
    from ares.game.planner import Planner

# Steering a running assessment is only meaningful while it is open for work.
_STEERABLE_PHASES = frozenset({CampaignPhase.DISCOVERY, CampaignPhase.REVIEW})


def _dedup(refs: tuple[EvidenceRef, ...]) -> tuple[EvidenceRef, ...]:
    """Collapse refs by record_id keeping the LAST value (a re-imported, fresher
    report shares its record_id with the stale one and must win) at the id's first
    position, so the evidence set updates in place rather than growing stale copies."""
    by_id: dict[str, EvidenceRef] = {}
    for ref in refs:
        by_id[ref.record_id] = ref
    return tuple(by_id.values())


class ReviewOutcome(_Record):
    """The controller's terminal disposition for one finding after review(+clarify)."""

    finding_id: Id
    decision: ArtexReviewDecision
    accepted: bool
    clarification_rounds: int
    review: PlannerReview
    note: Text | None = None


class ReviewController:
    """Runs the review→(clarify)→decision cycle for findings, executing actions."""

    def __init__(
        self,
        planner: Planner,
        artex: ArtexAdapter,
        journal: Journal,
        budget: Budget,
        *,
        clarify_resource: str = "clarifications",
        max_clarification_rounds: int = 3,
        max_chat_polls: int = 3,
        poll_sleep_s: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._planner = planner
        self._artex = artex
        self._journal = journal
        self._budget = budget
        self._resource = clarify_resource
        self._max_rounds = max_clarification_rounds
        self._max_chat_polls = max_chat_polls
        self._poll_sleep_s = poll_sleep_s
        self._sleep = sleep
        self._cursors: dict[str, int] = {}

    def process_finding(
        self,
        ref: ArtexTaskRef,
        detail: FindingDetail,
        evidence_refs: tuple[EvidenceRef, ...],
        *,
        deployment_id: str | None,
        allowance: int,
        phase: CampaignPhase,
    ) -> ReviewOutcome:
        """Review a finding and, only through the controller, run bounded clarification."""
        finding_id = detail.summary.finding_id
        prior_questions: list[str] = []
        prior_answers: list[str] = []
        current = detail
        evidence = tuple(evidence_refs)
        rounds = 0

        while True:
            inputs = FindingReviewInputs(
                finding=current,
                evidence_refs=evidence,
                prior_questions=tuple(prior_questions),
                prior_answers=tuple(prior_answers),
                clarification_allowance=max(0, allowance - rounds),
                assessment_id=ref.task_id,
                deployment_id=deployment_id,
            )
            review = self._planner.review_finding(inputs)

            if review.decision is not ArtexReviewDecision.ASK_ARTEX:
                return self._finish(review, finding_id, rounds)

            # ask_artex: the controller — not the model — performs the clarification.
            if rounds >= self._max_rounds:
                return self._finish(review, finding_id, rounds, "max clarification rounds reached")
            blocked = self._validate_steer(ref, deployment_id, phase)
            if blocked is not None:
                return self._finish(review, finding_id, rounds, blocked)
            try:
                reservation = self._budget.reserve(self._resource, 1, f"clarify {finding_id}")
            except BudgetError:
                return self._finish(review, finding_id, rounds, "clarification budget exhausted")

            brief = self._brief(ref, deployment_id, review)
            ack = self._artex.steer(ref, brief, phase_closed=phase is CampaignPhase.STOPPED)
            self._budget.settle(reservation.reservation_id, 1)
            if not ack.accepted:
                return self._finish(review, finding_id, rounds, "steer not accepted by ARTEX")

            # A 202 ack is acceptance, not completion: wait (bounded) for the turn to
            # do work, then import the ACTUAL answer/updated evidence back to the reviewer.
            current, evidence, answer = self._observe_clarification(
                ref, detail, evidence, review, ack, rounds
            )
            prior_questions.extend(fingerprint(q) for q in review.questions)
            prior_answers.append(answer)
            rounds += 1

    def _observe_clarification(
        self,
        ref: ArtexTaskRef,
        detail: FindingDetail,
        evidence: tuple[EvidenceRef, ...],
        review: PlannerReview,
        ack: object,
        rounds: int,
    ) -> tuple[FindingDetail, tuple[EvidenceRef, ...], str]:
        """Wait (bounded) for the clarification turn, then import its actual result (§8.3).

        Chat is asynchronous, so a 202 ack means the question was accepted, not
        answered. This polls chat status + activity up to a bound, collects the
        answer/work as durable evidence, then re-imports the finding, the fresh
        report and bound traffic — the reviewer's next turn sees the real answer,
        not just a count, and the evidence set is updated rather than frozen.
        """
        finding_id = detail.summary.finding_id
        conversation_id = getattr(ack, "conversation_id", None)
        self._journal.record_event(
            "clarification_pending",
            payload={"finding_id": finding_id, "round": rounds + 1,
                     "conversation_id": conversation_id},
        )
        cursor = self._cursors.get(ref.task_id, 0)
        answer_refs: list[EvidenceRef] = []
        entries_seen = 0
        turn_done = False
        error: str | None = None
        for poll in range(self._max_chat_polls + 1):
            status = self._artex.chat_status(ref)
            page = self._artex.import_activity(ref, since=cursor)
            cursor = page.next_cursor
            self._cursors[ref.task_id] = cursor
            entries_seen += len(page.entries)
            if page.persisted is not None:
                answer_refs.append(page.persisted)
            if status.error:
                error = status.error
                break
            if status.settled:
                turn_done = True
                break
            if poll < self._max_chat_polls:
                self._sleep(self._poll_sleep_s)

        new_detail = self._artex.import_finding_detail(detail.summary)
        fresh: list[EvidenceRef] = list(answer_refs)
        fresh.append(self._artex.export_report(ref).evidence_ref)
        fresh.extend(self._artex.import_finding_traffic(finding_id))
        new_evidence = _dedup(evidence + tuple(fresh))

        self._journal.record_event(
            "clarification_round",
            payload={"finding_id": finding_id, "round": rounds + 1, "activity": entries_seen,
                     "turn_complete": turn_done, "error": error,
                     "new_evidence": len(new_evidence) - len(evidence)},
            refs=tuple(answer_refs),
        )
        answer = (
            f"round {rounds + 1}: turn_complete={turn_done}, error={error or 'none'}, "
            f"{entries_seen} activity entries, {len(fresh)} evidence artifacts imported"
        )
        return new_detail, new_evidence, answer

    # -- validation + helpers ----------------------------------------------
    def _validate_steer(
        self, ref: ArtexTaskRef, deployment_id: str | None, phase: CampaignPhase
    ) -> str | None:
        """Return a block reason, or None when steering this task is allowed (§8.3)."""
        if phase not in _STEERABLE_PHASES:
            return f"phase {phase.value} is not steerable"
        if ref.deployment_id != deployment_id:
            # A prose clarification never grants an old task access to a new build.
            return "deployment binding mismatch between task and finding"
        status = self._artex.poll_task(ref)
        if status.complete or status.paused:
            return f"task not steerable (status {status.native_status})"
        return None

    def _brief(
        self, ref: ArtexTaskRef, deployment_id: str | None, review: PlannerReview
    ) -> str:
        """A targeted, evidence-grounded clarification for the task main agent (§8.3)."""
        refs = ", ".join(r.record_id for r in review.evidence_refs) or "the imported report"
        questions = " ".join(f"({i + 1}) {q}" for i, q in enumerate(review.questions))
        return (
            f"Clarification for assessment {ref.task_id} (deployment {deployment_id}). "
            f"The claim is unverified; evidence to inspect: {refs}. "
            f"Please address, with attached observations: {questions} "
            "Stay within the already-registered scope, goals and assessment allowance; "
            "if setup or tools are unavailable, report inconclusive rather than resolved."
        )

    def _finish(
        self, review: PlannerReview, finding_id: str, rounds: int, note: str | None = None
    ) -> ReviewOutcome:
        # This controller only reviews findings, so the decision is an ArtexReviewDecision.
        decision = (
            review.decision
            if isinstance(review.decision, ArtexReviewDecision)
            else ArtexReviewDecision.HOLD
        )
        # An ask that cannot be continued settles as an explicit hold, not an accept.
        if decision is ArtexReviewDecision.ASK_ARTEX and note is not None:
            decision = ArtexReviewDecision.HOLD
        accepted = decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
        outcome = ReviewOutcome(
            finding_id=finding_id,
            decision=decision,
            accepted=accepted,
            clarification_rounds=rounds,
            review=review,
            note=note,
        )
        self._journal.record_event(
            "finding_outcome",
            payload={"finding_id": finding_id, "decision": decision.value,
                     "accepted": accepted, "rounds": rounds},
            refs=review.evidence_refs,
        )
        return outcome
