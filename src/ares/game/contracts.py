"""Shared contracts for the adversarial repair loop (handoff task R01).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

This module is the vocabulary every later slice shares:

* the active **profile** (§2.4): ``review_first`` now, ``verified`` deferred;
* the planner's bounded **action** set (§5.1), profile-gated; and — the point of
  R01 — the **four separate status axes** (§6.3) that must never collapse into a
  single "is it fixed?" flag:

  1. ``NativeClaim``       — what ARTEX/Blue/retest *claimed* (preserved, never trusted);
  2. ``PlannerReview``     — an LLM's critical reading → at most ``review_accepted``;
  3. ``ExecutionEvidence`` — what a trusted runner actually *observed*;
  4. ``Confirmation``      — the independent verdict (confirmed/needs_validation/rejected).

The load-bearing invariants (AGENTS.md rule #2, §2.4, §9.6):

* a planner review NEVER yields ``confirmed`` — it yields ``review_accepted``;
* ``Confirmation(verdict=confirmed)`` REQUIRES recorded ``ExecutionEvidence``;
* ``Acceptance(kind=verified_accepted)`` REQUIRES a ``confirmed`` confirmation and
  gate references; ``review_selected`` is the review-first working-continuation
  status and never silently becomes ``verified_accepted``.

Nothing here runs anything; these are frozen pydantic records.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

SCHEMA_VERSION = 1

# Identifier/text constraints (same shape as ares.app.review for consistency).
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class _Record(BaseModel):
    """Base for every contract record: frozen, no stray fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# --------------------------------------------------------------------------- #
# Enums — profile, phases, planner actions, decisions, verdicts
# --------------------------------------------------------------------------- #
class ActiveProfile(StrEnum):
    """Which assurance profile a campaign runs under (§2.4)."""

    REVIEW_FIRST = "review_first"
    VERIFIED = "verified"


class CampaignPhase(StrEnum):
    """Serial phases of the first-version loop (§7, §16.1)."""

    SETUP = "setup"
    DISCOVERY = "discovery"
    REVIEW = "review"
    REPAIR = "repair"
    CHALLENGE = "challenge"
    CONTINUATION = "continuation"
    STOPPED = "stopped"


class PlannerAction(StrEnum):
    """The narrow controller tool surface the planner may propose (§5.1).

    The planner emits one of these; it has no shell, no arbitrary API, and no
    allowlist write. The two ``*_VERIFIED_ONLY`` members are available only under
    the ``verified`` profile.
    """

    CONTINUE_DISCOVERY = "continue_discovery"
    STEER_RED = "steer_red"
    CLOSE_DISCOVERY_PHASE = "close_discovery_phase"
    REQUEST_EVIDENCE = "request_evidence"
    REQUEST_RED_CLARIFICATION = "request_red_clarification"
    ACCEPT_FINDING_FOR_BLUE = "accept_finding_for_blue"
    REQUEST_BLUE_REPAIR = "request_blue_repair"
    REQUEST_BLUE_CLARIFICATION = "request_blue_clarification"
    REQUEST_BLUE_REVISION = "request_blue_revision"
    REQUEST_CANDIDATE_CHALLENGE = "request_candidate_challenge"
    PROPOSE_WORKING_CONTINUATION = "propose_working_continuation"
    HOLD = "hold"
    PROPOSE_STOP = "propose_stop"
    # Verified-extension only (§5.1, §2.4): need executed-gate prerequisites.
    REQUEST_CONFIRMATION = "request_confirmation"
    PROPOSE_ACCEPTANCE = "propose_acceptance"


VERIFIED_ONLY_ACTIONS: frozenset[PlannerAction] = frozenset({
    PlannerAction.REQUEST_CONFIRMATION,
    PlannerAction.PROPOSE_ACCEPTANCE,
})
REVIEW_FIRST_ACTIONS: frozenset[PlannerAction] = frozenset(PlannerAction) - VERIFIED_ONLY_ACTIONS


def action_allowed(profile: ActiveProfile, action: PlannerAction) -> bool:
    """True iff ``action`` may be proposed under ``profile`` (§2.4, §5.1).

    Verified-only actions are rejected under ``review_first``; every action is
    allowed under ``verified``.
    """
    if profile is ActiveProfile.VERIFIED:
        return True
    return action not in VERIFIED_ONLY_ACTIONS


class ArtexReviewDecision(StrEnum):
    """Planner dispositions when reviewing an ARTEX finding (§9.6)."""

    ACCEPT_FOR_BLUE = "accept_for_blue"
    ASK_ARTEX = "ask_artex"
    HOLD = "hold"
    DECLINE_FOR_REPAIR = "decline_for_repair"


class BlueReviewDecision(StrEnum):
    """Planner dispositions when reviewing a Blue candidate (§9.6)."""

    ACCEPT_FOR_RED_CHALLENGE = "accept_for_red_challenge"
    ASK_BLUE = "ask_blue"
    REVISE_BLUE = "revise_blue"
    HOLD = "hold"


class ConfirmationVerdict(StrEnum):
    """Executed-verification outcome taxonomy (§9.3, config rule #2)."""

    CONFIRMED = "confirmed"
    NEEDS_VALIDATION = "needs_validation"
    REJECTED = "rejected"


class VerificationStatus(StrEnum):
    """The independent-verification axis value for a subject (§6.3).

    ``NOT_EVALUATED`` is the default and the only honest value when no executed
    check has run — which, in the review-first profile, is the normal case.
    """

    NOT_EVALUATED = "not_evaluated"
    NEEDS_VALIDATION = "needs_validation"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"


class AcceptanceKind(StrEnum):
    """How a candidate became (or did not become) the working source (§13.1)."""

    REVIEW_SELECTED = "review_selected"
    VERIFIED_ACCEPTED = "verified_accepted"


class GateStatus(StrEnum):
    """Per-gate outcome; ``NOT_EXECUTED`` never counts as a pass (§11.2)."""

    PASS = "pass"  # noqa: S105  (gate outcome, not a secret)
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    NOT_EXECUTED = "not_executed"


Confidence = Literal["low", "medium", "high"]
RecordedBy = Literal["operator", "controller", "trusted_runner", "artex", "cai", "blue", "planner"]
ClaimSource = Literal["artex", "cai", "blue", "retest"]
ReviewSubject = Literal["finding", "blue_candidate"]
EvidenceKind = Literal[
    "request_response", "effect", "diff", "report", "trace", "retest", "control"
]


# --------------------------------------------------------------------------- #
# Value objects
# --------------------------------------------------------------------------- #
class Provenance(_Record):
    """Who recorded a fact and when — attached to every axis record (§6.1)."""

    recorded_by: RecordedBy
    recorded_at: AwareDatetime
    note: Text | None = None


class EvidenceRef(_Record):
    """An immutable pointer to a stored artifact (§6.1, §8.2).

    The payload itself lives in the journal/evidence store; this carries only the
    reference, its kind, an optional content hash, and whether it is a redacted
    (publication-safe) view.
    """

    record_id: Id
    kind: EvidenceKind
    sha256: Sha256 | None = None
    redacted: bool = False


# --- Axis 1: native agent verdict (preserved, never trusted) --------------- #
class NativeClaim(_Record):
    """What an agent (ARTEX/Blue) or a native retest *claimed* (§6.3, §8.2).

    Preserved verbatim with its provenance. A native ``verified``/``fixed`` label
    here is an input, never an ARES truth: it does not set the verification axis.
    """

    source: ClaimSource
    label: Label  # the native status string, e.g. "verified", "reported", "fixed"
    poe_level: Label | None = None  # ARTEX proof-of-exploitation level, if exposed
    rationale: Text | None = None
    provenance: Provenance


# --- Axis 2: planner review (critical reading → review_accepted at most) ---- #
class PlannerReview(_Record):
    """An LLM's critical review of a finding or a Blue candidate (§9.6).

    A review is a *disposition*, never an execution record. ``accepted`` means
    ``review_accepted`` — it can send work onward, but it cannot confirm a
    vulnerability or verify a repair.
    """

    subject: ReviewSubject
    decision: ArtexReviewDecision | BlueReviewDecision
    rationale: Text
    confidence: Confidence
    evidence_refs: tuple[EvidenceRef, ...] = ()
    assumptions: tuple[Text, ...] = Field(default=(), max_length=50)
    questions: tuple[Text, ...] = Field(default=(), max_length=50)
    provenance: Provenance

    @model_validator(mode="after")
    def _decision_matches_subject(self) -> Self:
        if self.subject == "finding" and not isinstance(self.decision, ArtexReviewDecision):
            raise ValueError("a finding review must use an ArtexReviewDecision")
        if self.subject == "blue_candidate" and not isinstance(self.decision, BlueReviewDecision):
            raise ValueError("a blue_candidate review must use a BlueReviewDecision")
        return self

    @property
    def accepted(self) -> bool:
        """True when the review passes the subject onward (review_accepted)."""
        return self.decision in (
            ArtexReviewDecision.ACCEPT_FOR_BLUE,
            BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
        )


# --- Axis 3: recorded execution evidence (what a trusted runner observed) --- #
class ExecutionEvidence(_Record):
    """A trusted runner's record of an actually-executed check (§6.1, §9.2).

    This is the only thing that can back a ``confirmed`` verdict. It names the
    deployment it ran against, the expected vs. observed effect, and the control
    results; a script that merely printed "confirmed" is not this.
    """

    effect_id: Id
    deployment_id: Id
    expected: Text
    observed: Text
    controls: tuple[Text, ...] = Field(default=(), max_length=50)
    evidence_refs: tuple[EvidenceRef, ...] = Field(min_length=1, max_length=100)
    ran_by: Literal["trusted_runner", "operator"]
    provenance: Provenance


# --- Axis 4: independent verification verdict ------------------------------ #
class Confirmation(_Record):
    """The independent verification verdict for a subject (§9.3).

    ``confirmed`` REQUIRES ``execution`` evidence (config rule #2). ``rejected``
    REQUIRES at least one control (valid controls are what establish that the
    claim does not hold). ``needs_validation`` is the honest value when evidence
    is missing/unsupported/ambiguous.
    """

    verdict: ConfirmationVerdict
    reason: Text
    execution: ExecutionEvidence | None = None
    provenance: Provenance

    @model_validator(mode="after")
    def _verdict_requires_evidence(self) -> Self:
        if self.verdict is ConfirmationVerdict.CONFIRMED and self.execution is None:
            raise ValueError(
                "a 'confirmed' verdict requires recorded ExecutionEvidence "
                "(AGENTS.md rule #2: an executed PoC with an observable side effect)"
            )
        if self.verdict is ConfirmationVerdict.REJECTED:
            if self.execution is None or not self.execution.controls:
                raise ValueError("a 'rejected' verdict requires executed controls")
        return self

    @property
    def status(self) -> VerificationStatus:
        return VerificationStatus(self.verdict.value)


# --------------------------------------------------------------------------- #
# ClaimStatus — the four axes bound together, with the no-collapse guarantee
# --------------------------------------------------------------------------- #
class ClaimStatus(_Record):
    """The full, un-collapsed status of one finding or candidate (§6.3).

    Each axis is an independent optional field. The verification axis is DERIVED
    from ``confirmation`` only — never from ``native`` or ``review`` — so a native
    or model label can never, structurally, promote a subject to confirmed.
    """

    native: NativeClaim | None = None
    review: PlannerReview | None = None
    confirmation: Confirmation | None = None

    @property
    def review_accepted(self) -> bool:
        return self.review is not None and self.review.accepted

    @property
    def verification_status(self) -> VerificationStatus:
        """Derived from executed confirmation alone (§6.3)."""
        if self.confirmation is None:
            return VerificationStatus.NOT_EVALUATED
        return self.confirmation.status


# --------------------------------------------------------------------------- #
# Acceptance — review_selected vs verified_accepted, with the gating guarantee
# --------------------------------------------------------------------------- #
class Acceptance(_Record):
    """Why a candidate became the working/accepted source (§13.1).

    ``review_selected`` (review-first) needs a review decision and preserves the
    checks that did not run. ``verified_accepted`` (stronger profile) needs a
    ``confirmed`` confirmation AND gate references; it can never be inferred from
    a review selection or from being reused as a parent.
    """

    candidate_id: Id
    kind: AcceptanceKind
    status: ClaimStatus
    gate_refs: tuple[EvidenceRef, ...] = ()
    missing_checks: tuple[Text, ...] = Field(default=(), max_length=100)
    provenance: Provenance

    @model_validator(mode="after")
    def _kind_requires_support(self) -> Self:
        if self.kind is AcceptanceKind.REVIEW_SELECTED:
            if self.status.review is None:
                raise ValueError("review_selected requires a planner review decision")
        else:  # VERIFIED_ACCEPTED
            if self.status.verification_status is not VerificationStatus.CONFIRMED:
                raise ValueError(
                    "verified_accepted requires a 'confirmed' verification verdict"
                )
            if not self.gate_refs:
                raise ValueError("verified_accepted requires gate references")
        return self
