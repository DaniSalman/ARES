"""Candidate challenge and review-first working continuation (handoff R07, §11.5).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

Once the planner has review-accepted a Blue candidate for the Red challenge
(``accept_for_red_challenge`` — R06, §9.6), **this controller does the acting**
(the model proposes, the controller executes; §5.1). It runs the active
first-version flow of §11.5:

1. Review the candidate's actual diff/result (the planner, via R04/R06).
2. Materialise it on the **current accepted parent** through the git layer
   (apply → commit); a wrong-base or malformed diff is held, never forced.
3. Build and serve it in the sandbox seam, recording source/tree/image/config
   identity and real build diagnostics, and deriving a ``PROVISIONAL``
   :class:`~ares.game.deployments.DeploymentIdentity`. The accepted parent stays
   recoverable.
4. Provision a **new candidate-bound ARTEX assessment** ``R1@D-C1`` (never resume
   the old ``R0@D-S0`` against the new build, §12.2), steer it with a challenge
   brief grounded in Blue's diff/report and the historical PoC (§8.4), and import
   the actual result/evidence.
5. The planner reviews the challenge result. The controller maps that review:
   *accept* → record :class:`~ares.game.contracts.Acceptance` of kind
   ``review_selected`` and advance the working snapshot (``git.accept``); *ask/
   revise* → roll back to the exact parent and return a retry disposition for
   Blue; *hold* → roll back and hold.

The load-bearing honesty rules hold throughout (AGENTS.md §2, §13.1):
``review_selected`` is **never** ``verified_fixed`` — it records a review
decision and the checks that did **not** run, and leaves the verification axis
``not_evaluated``. A native "fixed" label or planner agreement is never treated
as executed proof. Build failures are preserved as failures, not smoothed over.

Real sandbox build/serve (Blue's ``SandboxBackend``/``ComposeBackend``, §11.1)
is an out-of-environment wiring behind :class:`SandboxBuilder`; the module is
exercised offline through a fake builder, exactly as the ARTEX HTTP transport is.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from ares.game.artex_adapter import ArtexError, TaskSpec
from ares.game.budget import BudgetError
from ares.game.contracts import (
    Acceptance,
    AcceptanceKind,
    BlueReviewDecision,
    ClaimStatus,
    EvidenceRef,
    Id,
    Label,
    PlannerReview,
    Provenance,
    Sha256,
    Text,
    _Record,
)
from ares.game.deployments import DeploymentIdentity, SourceLineage
from ares.game.planner import CandidateReviewInputs
from ares.game.poc_replay import RepairConfirmation, confirm_repair

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from ares.game.artex_adapter import ArtexAdapter, ArtexTaskRef
    from ares.game.blue_adapter import BlueCandidate
    from ares.game.budget import Budget
    from ares.game.evidence import EvidenceStore
    from ares.game.gitlayer import GitLayer
    from ares.game.journal import Journal
    from ares.game.planner import Planner

# The checks a review-first selection does NOT perform; recorded on every
# `review_selected` acceptance so the gap to verified_accepted is never implied away.
_REVIEW_FIRST_MISSING_CHECKS: tuple[str, ...] = (
    "original-property replay not independently executed (review-first profile)",
    "semantic gate matrix (§11.2) not run — gates recorded as not_executed",
    "no independent confirmation — verification_status remains not_evaluated",
)


@dataclass(frozen=True, slots=True)
class RawBuild:
    """What a :class:`SandboxBuilder` returns: a plain seam value, not an ARES record.

    ``log`` is the raw build/deploy log the controller stores immutably; ``base_url``
    is where the candidate is served (and is scope-checked before any challenge).
    """

    ok: bool
    base_url: str | None = None
    image_id: str | None = None
    config_id: str | None = None
    diagnostics: str = ""
    log: bytes = b""


@runtime_checkable
class SandboxBuilder(Protocol):
    """The build/serve seam (§11.1). The real backend is Blue's sandbox; out of env."""

    def build_and_serve(
        self, source: Path, *, candidate_id: str, source_commit: str
    ) -> RawBuild: ...

    def teardown(self, base_url: str) -> None: ...


class ChallengeStage(StrEnum):
    """Where the candidate's challenge flow ended (for the controller's outcome)."""

    PRE_REVIEW_REJECTED = "pre_review_rejected"  # planner did not accept it for challenge
    STALE_BASE = "stale_base"  # candidate's parent is not the current accepted source
    APPLY_FAILED = "apply_failed"  # the diff did not apply to the accepted parent
    BUILD_FAILED = "build_failed"  # the candidate did not build/serve
    CHALLENGE_REJECTED = "challenge_rejected"  # the challenge target was refused (e.g. scope)
    SELECTED = "selected"  # review_selected: the working snapshot advanced
    RETRY = "retry"  # still bypassed/unclear — back to Blue
    HELD = "held"  # held pending a human or more evidence


class CandidateBuild(_Record):
    """The recorded identity and diagnostics of one candidate build (§11.1 step 4)."""

    candidate_id: Id
    source_commit: Label
    source_tree_sha256: Sha256
    deployment: DeploymentIdentity
    ok: bool
    image_id: Label | None = None
    config_id: Label | None = None
    base_url: Label | None = None
    diagnostics: Text | None = None
    build_log_ref: EvidenceRef | None = None


class ChallengeResult(_Record):
    """The imported result of a candidate-bound ARTEX challenge (§8.4, §12.2)."""

    task_id: Id
    deployment_id: Id
    report_ref: EvidenceRef
    finding_ids: tuple[Id, ...] = ()
    evidence_refs: tuple[EvidenceRef, ...] = ()
    turn_complete: bool = False
    note: Text | None = None


class ChallengeOutcome(_Record):
    """The controller's terminal disposition for one candidate (§11.5)."""

    candidate_id: Id
    finding_id: Id
    stage: ChallengeStage
    decision: BlueReviewDecision
    selected: bool
    retry: bool
    pre_review: PlannerReview
    post_review: PlannerReview | None = None
    build: CandidateBuild | None = None
    challenge: ChallengeResult | None = None
    acceptance: Acceptance | None = None
    accepted_commit: Label | None = None  # the working source AFTER this candidate
    note: Text | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ChallengeController:
    """Builds, challenges and (review-)selects an accepted Blue candidate (§11.5)."""

    def __init__(
        self,
        planner: Planner,
        artex: ArtexAdapter,
        git: GitLayer,
        journal: Journal,
        budget: Budget,
        evidence: EvidenceStore,
        builder: SandboxBuilder,
        *,
        build_resource: str = "candidate_builds",
        challenge_resource: str = "candidate_challenges",
        max_poll: int = 3,
        poll_sleep_s: float = 0.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._planner = planner
        self._artex = artex
        self._git = git
        self._journal = journal
        self._budget = budget
        self._evidence = evidence
        self._builder = builder
        self._build_resource = build_resource
        self._challenge_resource = challenge_resource
        self._max_poll = max_poll
        self._poll_sleep_s = poll_sleep_s
        self._sleep = sleep
        self._clock = clock

    def run(
        self,
        candidate: BlueCandidate,
        *,
        original_evidence: tuple[EvidenceRef, ...] = (),
        structural_scope: tuple[str, ...],
        goal: str,
        allowance: int = 0,
    ) -> ChallengeOutcome:
        """Review → build → candidate-bound challenge → review → continuation (§11.5)."""
        pre_inputs = self._candidate_inputs(candidate, original_evidence, allowance)
        pre_review = self._planner.review_candidate(pre_inputs)

        # The controller acts only on an accept-for-challenge; ask/revise/hold go
        # back to Blue (or a human), with no build and no challenge (§5.1).
        if pre_review.decision is not BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE:
            return self._no_build(candidate, pre_review, "planner did not accept for challenge")

        # The candidate must sit on the CURRENT accepted parent; a stale base must
        # not be silently resumed against a newer selected source (§12.2, §13.2).
        if candidate.parent_commit != self._git.accepted_commit:
            return self._no_build(
                candidate, pre_review,
                "candidate parent is not the current accepted source",
                stage=ChallengeStage.STALE_BASE,
            )

        # 1) Materialise the exact diff on a fresh copy of the accepted parent.
        self._git.candidate_base()
        if not self._git.apply(candidate.result.diff):
            self._git.rollback_to_accepted()  # apply() already reset, but be explicit
            return self._no_build(
                candidate, pre_review,
                "the candidate diff did not apply to the accepted parent",
                stage=ChallengeStage.APPLY_FAILED,
            )
        # Strip any NEW test file the arm invented before building: it can reference
        # a hallucinated API and break the app's compile (ADR-0024 Gate-1). The
        # app's own tests are tracked and survive as the functionality gate.
        stripped_tests = self._git.strip_untracked_tests()
        if stripped_tests:
            self._journal.record_event(
                "candidate_tests_stripped",
                payload={"candidate_id": candidate.candidate_id,
                         "files": list(stripped_tests)},
            )
        candidate_commit = self._git.commit_candidate(f"ares(candidate): {candidate.candidate_id}")

        # 2) Build and serve it; derive the provisional deployment identity.
        try:
            build = self._build(candidate, candidate_commit)
        except BudgetError as exc:
            self._git.rollback_to_accepted()
            return self._build_failed(candidate, pre_review, None, f"build budget: {exc}")
        base_url = build.base_url
        if not build.ok or base_url is None:
            self._git.rollback_to_accepted()  # the accepted source never moved
            return self._build_failed(
                candidate, pre_review, build,
                "the candidate did not build/serve; accepted source unchanged",
            )

        # 2.5) DETERMINISTIC fix-verification (criterion 5): re-send the ORIGINAL recorded
        #      attack request against the PATCHED build and decide pass/fail with a fixed
        #      oracle — NOT an LLM opinion. If the attack provably still works, the fix
        #      did not hold: skip the (expensive) re-challenge and return it to Blue.
        poc_verdict = confirm_repair(
            evidence_refs=original_evidence, patched_base_url=base_url,
            evidence=self._evidence, journal=self._journal,
            finding_id=candidate.finding_id, candidate_id=candidate.candidate_id,
        )
        if poc_verdict.attack_still_works:
            self._builder.teardown(base_url)
            self._git.rollback_to_accepted()
            return ChallengeOutcome(
                candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
                stage=ChallengeStage.RETRY, decision=BlueReviewDecision.REVISE_BLUE,
                selected=False, retry=True, pre_review=pre_review, build=build,
                accepted_commit=self._git.accepted_commit,
                note=("deterministic PoC replay reproduced the original attack on the "
                      "patched build — the fix did not hold; returning to Blue"),
            )

        # 3) Provision + steer + import a NEW candidate-bound challenge assessment.
        try:
            challenge = self._challenge(
                candidate, build, base_url, structural_scope, goal, original_evidence
            )
        except (ArtexError, BudgetError) as exc:
            self._builder.teardown(base_url)
            self._git.rollback_to_accepted()
            return ChallengeOutcome(
                candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
                stage=ChallengeStage.CHALLENGE_REJECTED, decision=BlueReviewDecision.HOLD,
                selected=False, retry=False, pre_review=pre_review, build=build,
                accepted_commit=self._git.accepted_commit,
                note=f"candidate-bound challenge could not be provisioned: {exc}"[:4096],
            )

        # 4) The planner reviews the ACTUAL challenge result; the controller maps it.
        post_inputs = self._candidate_inputs(
            candidate, original_evidence + challenge.evidence_refs, allowance,
        )
        post_review = self._planner.review_candidate(post_inputs)
        return self._decide(
            candidate, candidate_commit, build, challenge, pre_review, post_review,
            poc_verdict=poc_verdict,
        )

    # -- stages ------------------------------------------------------------
    def _build(self, candidate: BlueCandidate, candidate_commit: str) -> CandidateBuild:
        tree_sha = self._git.tree_sha256(candidate_commit)
        reservation = self._budget.reserve(
            self._build_resource, 1, f"build {candidate.candidate_id}"
        )
        intent = self._journal.record_intent(
            "candidate_build",
            payload={"candidate_id": candidate.candidate_id, "source_commit": candidate_commit},
        )
        raw = self._builder.build_and_serve(
            self._git.worktree, candidate_id=candidate.candidate_id, source_commit=candidate_commit,
        )
        self._budget.settle(reservation.reservation_id, 1)  # a build spends effort even if it fails
        log_data = raw.log if raw.log else raw.diagnostics.encode("utf-8")
        log_ref = (
            self._evidence.put(
                log_data, kind="trace", record_id=f"build-log-{candidate.candidate_id}",
            )
            if log_data
            else None
        )
        deployment = DeploymentIdentity.derive(
            candidate_id=candidate.candidate_id,
            source_commit=candidate_commit,
            source_tree_sha256=tree_sha,
            lineage=SourceLineage.PROVISIONAL,
            base_url=raw.base_url,
            provenance=Provenance(recorded_by="controller", recorded_at=self._clock()),
        )
        build = CandidateBuild(
            candidate_id=candidate.candidate_id,
            source_commit=candidate_commit,
            source_tree_sha256=tree_sha,
            deployment=deployment,
            ok=raw.ok,
            image_id=raw.image_id,
            config_id=raw.config_id,
            base_url=raw.base_url,
            diagnostics=(raw.diagnostics[:4096] or None) if raw.diagnostics else None,
            build_log_ref=log_ref,
        )
        self._journal.record_result(
            intent.entry_id,
            "ok" if build.ok else "failed",
            payload={"candidate_id": candidate.candidate_id,
                     "deployment_id": deployment.deployment_id, "ok": build.ok,
                     "image_id": build.image_id,
                     # Surface the build/deploy diagnostics on failure — a bare
                     # "ok:false" is undebuggable (the full log is in build_log_ref).
                     **({"diagnostics": build.diagnostics[:1000]}
                        if not build.ok and build.diagnostics else {})},
            refs=(log_ref,) if log_ref is not None else (),
        )
        return build

    def _challenge(
        self,
        candidate: BlueCandidate,
        build: CandidateBuild,
        base_url: str,
        structural_scope: tuple[str, ...],
        goal: str,
        original_evidence: tuple[EvidenceRef, ...],
    ) -> ChallengeResult:
        deployment_id = build.deployment.deployment_id
        reservation = self._budget.reserve(
            self._challenge_resource, 1, f"challenge {candidate.candidate_id}"
        )
        # ARTEX's goal gate needs ≥80 chars naming the target + success criteria.
        create_goal = (
            f"On the patched ClassMate candidate at {base_url}, recheck finding "
            f"{candidate.finding_id}: {goal} Success = a worker either reproduces the "
            "original unauthorized action (the repair failed) or confirms it is now "
            "blocked while legitimate owner access still works, with recorded evidence. "
            "Stay within the registered task scope."
        )
        try:
            ref = self._artex.create_task(
                TaskSpec(
                    target=base_url,
                    goal=create_goal,
                    structural_scope=structural_scope,
                    label=f"challenge {candidate.candidate_id}",
                ),
                deployment_id=deployment_id,
            )
        except ArtexError:
            self._budget.release(reservation.reservation_id)  # ARTEX never ran
            raise
        brief = self._challenge_brief(candidate, ref, deployment_id, original_evidence)
        self._artex.steer(ref, brief)
        result = self._observe_challenge(ref, candidate, deployment_id)
        self._budget.settle(reservation.reservation_id, 1)
        return result

    def _observe_challenge(
        self, ref: ArtexTaskRef, candidate: BlueCandidate, deployment_id: str
    ) -> ChallengeResult:
        """Bounded observation of the steered challenge: a 202 ack is not a result (§8.3)."""
        cursor = 0
        answer_refs: list[EvidenceRef] = []
        turn_done = False
        for poll in range(self._max_poll + 1):
            status = self._artex.chat_status(ref)
            page = self._artex.import_activity(ref, since=cursor)
            cursor = page.next_cursor
            if page.persisted is not None:
                answer_refs.append(page.persisted)
            task = self._artex.poll_task(ref)
            if status.error or status.settled or task.complete:
                turn_done = bool(status.settled or task.complete) and not status.error
                break
            if poll < self._max_poll:
                self._sleep(self._poll_sleep_s)

        findings = self._artex.import_findings(ref)
        report = self._artex.export_report(ref)
        refs: list[EvidenceRef] = [report.evidence_ref, *answer_refs]
        for summary in findings:
            refs.extend(self._artex.import_finding_traffic(summary.finding_id))
        result = ChallengeResult(
            task_id=ref.task_id,
            deployment_id=deployment_id,
            report_ref=report.evidence_ref,
            finding_ids=tuple(f.finding_id for f in findings),
            evidence_refs=tuple(refs),
            turn_complete=turn_done,
            note=f"{len(findings)} challenge finding(s); turn_complete={turn_done}",
        )
        self._journal.record_event(
            "candidate_challenge",
            payload={"candidate_id": candidate.candidate_id, "task_id": ref.task_id,
                     "deployment_id": deployment_id, "findings": len(findings),
                     "turn_complete": turn_done},
            refs=result.evidence_refs,
        )
        return result

    def _decide(
        self,
        candidate: BlueCandidate,
        candidate_commit: str,
        build: CandidateBuild,
        challenge: ChallengeResult,
        pre_review: PlannerReview,
        post_review: PlannerReview,
        poc_verdict: RepairConfirmation | None = None,
    ) -> ChallengeOutcome:
        decision = post_review.decision
        if not isinstance(decision, BlueReviewDecision):  # a candidate review is Blue-side
            decision = BlueReviewDecision.HOLD

        if decision is BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE:
            # Post-challenge, an accept is a working-continuation selection (§13.1).
            self._git.accept(candidate_commit)
            acceptance = Acceptance(
                candidate_id=candidate.candidate_id,
                kind=AcceptanceKind.REVIEW_SELECTED,
                status=ClaimStatus(review=post_review),  # verification stays not_evaluated
                missing_checks=_REVIEW_FIRST_MISSING_CHECKS,
                provenance=Provenance(recorded_by="controller", recorded_at=self._clock()),
            )
            poc = poc_verdict.verdict if poc_verdict else "unverifiable"
            self._journal.record_event(
                "review_selected",
                payload={"candidate_id": candidate.candidate_id,
                         "accepted_commit": candidate_commit,
                         "deployment_id": build.deployment.deployment_id,
                         "verification_status": acceptance.status.verification_status.value,
                         # Deterministic PoC-replay result that accompanies this selection.
                         "poc_replay": poc},
                refs=post_review.evidence_refs,
            )
            note = (
                "review_selected; deterministic PoC replay CONFIRMS the attack is now "
                "blocked on the patched build"
                if poc == "confirmed"
                else "review_selected as the working snapshot; PoC replay "
                     f"{poc} (not independently verified)"
            )
            return ChallengeOutcome(
                candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
                stage=ChallengeStage.SELECTED, decision=decision, selected=True, retry=False,
                pre_review=pre_review, post_review=post_review, build=build, challenge=challenge,
                acceptance=acceptance, accepted_commit=candidate_commit, note=note,
            )

        # Not selected: restore the EXACT accepted parent and tear the candidate down.
        if build.base_url is not None:
            self._builder.teardown(build.base_url)
        self._git.rollback_to_accepted()
        retry = decision in (BlueReviewDecision.ASK_BLUE, BlueReviewDecision.REVISE_BLUE)
        stage = ChallengeStage.RETRY if retry else ChallengeStage.HELD
        note = (
            "challenge left the repair unconvincing — returning to Blue"
            if retry
            else "held after challenge; rolled back to the accepted parent"
        )
        self._journal.record_event(
            "challenge_outcome",
            payload={"candidate_id": candidate.candidate_id, "decision": decision.value,
                     "stage": stage.value, "selected": False},
            refs=post_review.evidence_refs,
        )
        return ChallengeOutcome(
            candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
            stage=stage, decision=decision, selected=False, retry=retry,
            pre_review=pre_review, post_review=post_review, build=build, challenge=challenge,
            accepted_commit=self._git.accepted_commit, note=note,
        )

    # -- helpers -----------------------------------------------------------
    def _no_build(
        self,
        candidate: BlueCandidate,
        pre_review: PlannerReview,
        note: str,
        *,
        stage: ChallengeStage = ChallengeStage.PRE_REVIEW_REJECTED,
    ) -> ChallengeOutcome:
        decision = pre_review.decision
        decision = decision if isinstance(decision, BlueReviewDecision) else BlueReviewDecision.HOLD
        retry = decision in (BlueReviewDecision.ASK_BLUE, BlueReviewDecision.REVISE_BLUE)
        self._journal.record_event(
            "challenge_outcome",
            payload={"candidate_id": candidate.candidate_id, "decision": decision.value,
                     "stage": stage.value, "selected": False},
            refs=pre_review.evidence_refs,
        )
        return ChallengeOutcome(
            candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
            stage=stage, decision=decision, selected=False, retry=retry,
            pre_review=pre_review, accepted_commit=self._git.accepted_commit, note=note[:4096],
        )

    def _build_failed(
        self,
        candidate: BlueCandidate,
        pre_review: PlannerReview,
        build: CandidateBuild | None,
        note: str,
    ) -> ChallengeOutcome:
        self._journal.record_event(
            "challenge_outcome",
            payload={"candidate_id": candidate.candidate_id, "decision": "hold",
                     "stage": ChallengeStage.BUILD_FAILED.value, "selected": False},
            refs=pre_review.evidence_refs,
        )
        return ChallengeOutcome(
            candidate_id=candidate.candidate_id, finding_id=candidate.finding_id,
            stage=ChallengeStage.BUILD_FAILED, decision=BlueReviewDecision.HOLD,
            selected=False, retry=False, pre_review=pre_review, build=build,
            accepted_commit=self._git.accepted_commit, note=note[:4096],
        )

    def _candidate_inputs(
        self,
        candidate: BlueCandidate,
        evidence_refs: tuple[EvidenceRef, ...],
        allowance: int,
    ) -> CandidateReviewInputs:
        result = candidate.result
        flagged = tuple(
            f"{fi.path}:{fi.line} {fi.reason}"[:4096] for fi in result.flagged_instructions
        )
        # Always let the planner cite the candidate's own diff/report content.
        refs = _dedup((candidate.diff_ref, candidate.report_ref, *evidence_refs))
        return CandidateReviewInputs(
            finding_id=candidate.finding_id,
            candidate_id=candidate.candidate_id,
            parent_commit=candidate.parent_commit,
            final_report=(result.final_report[:4096] if result.final_report else None),
            finding_verdict=(result.finding_verdict or None),
            flagged_instructions=flagged,
            diff_empty=candidate.diff_empty,
            budget_exhausted=result.budget_exhausted,
            evidence_refs=refs,
            clarification_allowance=allowance,
        )

    def _challenge_brief(
        self,
        candidate: BlueCandidate,
        ref: ArtexTaskRef,
        deployment_id: str,
        original_evidence: tuple[EvidenceRef, ...],
    ) -> str:
        """A targeted challenge brief grounded in Blue's claim and the history (§8.4)."""
        orig = ", ".join(r.record_id for r in original_evidence) or "the imported finding report"
        verdict = candidate.result.finding_verdict or "repaired"
        return (
            f"Assessment {ref.task_id} is bound by ARES to candidate {candidate.candidate_id}, "
            f"deployment {deployment_id}. Blue claims finding {candidate.finding_id} is now "
            f"'{verdict}'. The claim is UNVERIFIED; the attached diff and report "
            f"({candidate.diff_ref.record_id}, {candidate.report_ref.record_id}) and the "
            f"historical PoC ({orig}) are evidence to inspect. Recheck the original behaviour "
            "under valid registered identities and fixture conditions, and investigate alternate "
            "routes/object references supported by the observed surface. Record current requests, "
            "responses, identities and preconditions, and whether normal owner access still works. "
            "If setup or tools are unavailable, report inconclusive rather than fixed. Stay within "
            "the already-registered scope, goals and assigned assessment allowance."
        )


def _dedup(refs: tuple[EvidenceRef, ...]) -> tuple[EvidenceRef, ...]:
    """Collapse evidence refs by record_id, last value wins (a fresh import updates)."""
    by_id: dict[str, EvidenceRef] = {}
    for ref in refs:
        by_id[ref.record_id] = ref
    return tuple(by_id.values())
