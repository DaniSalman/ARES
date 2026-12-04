"""The outer planner as an independent report reviewer (handoff R04, §9.1, §9.6).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

The planner is the reasoning lead. For each ARTEX finding it reads the *original*
report and available evidence (not a category/signal pair, §9.6) and produces one
grounded **review disposition**:

* ``accept_for_blue`` — credible/actionable enough for repair analysis;
* ``ask_artex`` — a specific material gap warrants clarification/focused work;
* ``hold`` — material ambiguity persists or the clarification allowance is spent;
* ``decline_for_repair`` — the supplied material does not support a repair task.

The load-bearing rule (AGENTS.md #2, §9.1): **a review is not a confirmation.**
This module emits only a :class:`~ares.game.contracts.PlannerReview` (status
axis 2); it never constructs an ``ExecutionEvidence`` or a ``Confirmation`` and
never sets a verified status. ``accept_for_blue`` means *review_accepted* — it
can send work onward, but the finding's independent-verification status stays
``not_evaluated`` until executed evidence exists elsewhere.

Two guards keep decisions honest:

* **grounding** — a decision may only cite evidence it was actually given; a
  review that cites unknown evidence, or accepts without citing any, is held
  rather than trusted (no hallucinated support).
* **selective clarification** — ``ask_artex`` is bounded by a per-finding
  allowance and by question fingerprints, so the same question is not re-asked
  and not every finding is bounced back (§9.6).

The review *judgement* comes from an injected :class:`ReviewModel` (an LLM in
production); the deterministic :class:`OfflineReviewModel` here makes the loop
runnable and testable offline.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from pydantic import Field

from ares.game.artex_adapter import FindingDetail
from ares.game.contracts import (
    ArtexReviewDecision,
    Confidence,
    EvidenceRef,
    Id,
    PlannerReview,
    Provenance,
    Text,
    _Record,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.game.journal import Journal


class FindingReviewInputs(_Record):
    """Everything the planner needs to review one ARTEX finding (§9.6).

    ``evidence_refs`` are the immutable refs the planner is allowed to cite (the
    imported report, PoC, bound traffic). ``prior_questions`` holds the
    fingerprints of clarifications already asked for this finding, and
    ``clarification_allowance`` is how many more may be sent.
    """

    finding: FindingDetail
    evidence_refs: tuple[EvidenceRef, ...] = ()
    prior_questions: tuple[str, ...] = ()
    clarification_allowance: int = Field(default=0, ge=0)


class FindingReviewProposal(_Record):
    """A review model's proposed disposition, before the planner's honesty guards."""

    decision: ArtexReviewDecision
    rationale: Text
    confidence: Confidence
    cited_evidence: tuple[Id, ...] = ()  # record_ids the review relied on
    assumptions: tuple[Text, ...] = Field(default=(), max_length=50)
    questions: tuple[Text, ...] = Field(default=(), max_length=50)


@runtime_checkable
class ReviewModel(Protocol):
    """The judgement seam: an LLM reviewer in production, a fake in tests."""

    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


def fingerprint(question: str) -> str:
    """A stable fingerprint of a clarification question (case/space-insensitive)."""
    normalized = " ".join(question.lower().split())
    return hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:16]  # noqa: S324 - not security


class Planner:
    """Reviews imported findings and emits grounded, non-confirming dispositions."""

    def __init__(
        self,
        model: ReviewModel,
        *,
        journal: Journal | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._model = model
        self._journal = journal
        self._clock = clock

    def review_finding(self, inputs: FindingReviewInputs) -> PlannerReview:
        """Turn a model proposal into a grounded, bounded :class:`PlannerReview`."""
        proposal = self._model.review_finding(inputs)
        available = {ref.record_id: ref for ref in inputs.evidence_refs}
        cited = tuple(available[rid] for rid in proposal.cited_evidence if rid in available)
        unknown = tuple(rid for rid in proposal.cited_evidence if rid not in available)

        decision = proposal.decision
        questions: tuple[Text, ...] = ()
        notes: list[str] = []

        if unknown:
            # A review that leans on evidence it was never given is not trusted.
            decision = ArtexReviewDecision.HOLD
            notes.append(f"cited evidence not in review inputs ({', '.join(unknown)}) — held")
        elif decision is ArtexReviewDecision.ACCEPT_FOR_BLUE and not cited:
            decision = ArtexReviewDecision.HOLD
            notes.append("accept_for_blue cited no supplied evidence — held pending grounding")
        elif decision is ArtexReviewDecision.ASK_ARTEX:
            decision, questions, note = self._bound_clarification(inputs, proposal)
            if note:
                notes.append(note)

        rationale = proposal.rationale
        if notes:
            rationale = f"{rationale} [planner: {'; '.join(notes)}]"[:4096]

        review = PlannerReview(
            subject="finding",
            decision=decision,
            rationale=rationale,
            confidence=proposal.confidence,
            evidence_refs=cited,
            assumptions=proposal.assumptions,
            questions=questions,
            provenance=Provenance(recorded_by="planner", recorded_at=self._clock()),
        )
        if self._journal is not None:
            self._journal.record_event(
                "planner_review",
                payload={
                    "finding_id": inputs.finding.summary.finding_id,
                    "decision": decision.value,
                    "accepted": review.accepted,
                },
                refs=cited,
            )
        return review

    def _bound_clarification(
        self, inputs: FindingReviewInputs, proposal: FindingReviewProposal
    ) -> tuple[ArtexReviewDecision, tuple[Text, ...], str | None]:
        """Keep ``ask_artex`` only when it is warranted and not a repeat (§9.6)."""
        if not proposal.questions:
            return ArtexReviewDecision.HOLD, (), "ask_artex had no concrete question — held"
        if inputs.clarification_allowance <= 0:
            return ArtexReviewDecision.HOLD, (), "clarification allowance exhausted — held"
        fresh = tuple(q for q in proposal.questions if fingerprint(q) not in inputs.prior_questions)
        if not fresh:
            return ArtexReviewDecision.HOLD, (), "same clarification already asked — not re-asking"
        return ArtexReviewDecision.ASK_ARTEX, fresh, None


class OfflineReviewModel:
    """A deterministic, inspectable reviewer so the loop runs without an LLM.

    Rules, in order: stale/unbound report → ask for the missing proof; no evidence
    at all → decline; otherwise a coherent claim with evidence → accept, keeping
    the native label explicitly as *unverified*.
    """

    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        detail = inputs.finding
        ref_ids = tuple(ref.record_id for ref in inputs.evidence_refs)
        claim = detail.native_claim()

        if detail.report_stale or detail.missing_binding:
            return FindingReviewProposal(
                decision=ArtexReviewDecision.ASK_ARTEX,
                rationale=(
                    "The report is marked stale or carries no bound proof; the claimed "
                    "effect is not supported by current evidence."
                ),
                confidence="low",
                cited_evidence=ref_ids[:1],
                questions=(
                    "The report lacks a current bound response for the claimed effect; "
                    "attach the request/response that supports it under valid identities.",
                ),
            )
        if not inputs.evidence_refs:
            return FindingReviewProposal(
                decision=ArtexReviewDecision.DECLINE_FOR_REPAIR,
                rationale="No report or evidence was supplied, so there is nothing to review.",
                confidence="low",
            )
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale=(
                f"Native claim '{claim.label}' is coherent with the supplied report and "
                "evidence and is actionable for repair analysis."
            ),
            confidence="medium",
            cited_evidence=ref_ids,
            assumptions=(
                "The native verification label is preserved as unverified; this review "
                "does not independently confirm the effect.",
            ),
        )
