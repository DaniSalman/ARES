"""R04 planner review: grounded, bounded dispositions that never confirm."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from ares.game.artex_adapter import FindingDetail, FindingSummary
from ares.game.contracts import (
    ArtexReviewDecision,
    BlueReviewDecision,
    ClaimStatus,
    EvidenceRef,
    Provenance,
    VerificationStatus,
)
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal
from ares.game.planner import (
    CandidateReviewInputs,
    CandidateReviewProposal,
    FindingReviewInputs,
    FindingReviewProposal,
    LiteLLMReviewModel,
    OfflineReviewModel,
    Planner,
    ReviewModelError,
    fingerprint,
)

_DIFF_REF = EvidenceRef(record_id="blue-diff-C1", kind="diff")

_PROV = Provenance(recorded_by="artex", recorded_at=datetime(2026, 12, 4, tzinfo=UTC))
_REPORT = EvidenceRef(record_id="artex-report-F1", kind="report")
_ASK_Q = (
    "The report lacks a current bound response for the claimed effect; "
    "attach the request/response that supports it under valid identities."
)


def _detail(
    *, stale: bool = False, missing: bool = False, status: str = "verified"
) -> FindingDetail:
    return FindingDetail(
        summary=FindingSummary(finding_id="F1", title="idor", native_status=status),
        native_status=status,
        report_stale=stale,
        missing_binding=missing,
        provenance=_PROV,
    )


def _inputs(detail: FindingDetail, *, evidence: bool = True, allowance: int = 0,
           prior: tuple[str, ...] = ()) -> FindingReviewInputs:
    return FindingReviewInputs(
        finding=detail,
        evidence_refs=(_REPORT,) if evidence else (),
        prior_questions=prior,
        clarification_allowance=allowance,
    )


def _planner() -> Planner:
    return Planner(OfflineReviewModel())


# -- the core invariant: review acceptance is not confirmation --------------
def test_accept_for_blue_is_review_accepted_not_confirmed() -> None:
    review = _planner().review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert review.accepted is True
    assert review.evidence_refs == (_REPORT,)

    status = ClaimStatus(review=review)
    assert status.review_accepted is True
    assert status.verification_status is VerificationStatus.NOT_EVALUATED  # never confirmed


# -- selective clarification ------------------------------------------------
def test_ask_artex_when_proof_is_missing_and_allowance_remains() -> None:
    review = _planner().review_finding(_inputs(_detail(missing=True), allowance=1))
    assert review.decision is ArtexReviewDecision.ASK_ARTEX
    assert review.questions and review.accepted is False


def test_ask_downgrades_to_hold_when_allowance_is_exhausted() -> None:
    review = _planner().review_finding(_inputs(_detail(missing=True), allowance=0))
    assert review.decision is ArtexReviewDecision.HOLD
    assert review.questions == ()
    assert "allowance exhausted" in review.rationale


def test_ask_downgrades_to_hold_when_the_same_question_was_asked() -> None:
    review = _planner().review_finding(
        _inputs(_detail(missing=True), allowance=3, prior=(fingerprint(_ASK_Q),))
    )
    assert review.decision is ArtexReviewDecision.HOLD
    assert "already asked" in review.rationale


def test_decline_when_no_material_supplied() -> None:
    review = _planner().review_finding(_inputs(_detail(), evidence=False))
    assert review.decision is ArtexReviewDecision.DECLINE_FOR_REPAIR
    assert review.accepted is False


# -- grounding guards -------------------------------------------------------
class _CitesUnknown:
    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale="looks solid",
            confidence="high",
            cited_evidence=("ghost-ref",),
        )


class _AcceptsWithoutCiting:
    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        return FindingReviewProposal(
            decision=ArtexReviewDecision.ACCEPT_FOR_BLUE,
            rationale="trust me",
            confidence="high",
        )


def test_citing_evidence_not_in_inputs_is_held() -> None:
    review = Planner(_CitesUnknown()).review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.HOLD
    assert review.evidence_refs == ()
    assert "not in review inputs" in review.rationale


def test_accept_without_any_citation_is_held() -> None:
    review = Planner(_AcceptsWithoutCiting()).review_finding(_inputs(_detail()))
    assert review.decision is ArtexReviewDecision.HOLD
    assert "pending grounding" in review.rationale


# -- misc -------------------------------------------------------------------
def test_fingerprint_is_case_and_space_insensitive() -> None:
    assert fingerprint("Hello   World") == fingerprint("hello world")
    assert fingerprint("a") != fingerprint("b")


def test_review_is_journaled(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "game.jsonl", "run1")
    Planner(OfflineReviewModel(), journal=journal).review_finding(_inputs(_detail()))
    events = [e for e in journal.entries if e.action == "planner_review"]
    assert events and events[0].payload["decision"] == "accept_for_blue"
    assert events[0].payload["accepted"] is True


# ---------------------------------------------------------------------------
# The concrete LiteLLM-backed reviewer (§5.3)
# ---------------------------------------------------------------------------
def _resp(content: str, *, pt: int = 11, ct: int = 7) -> SimpleNamespace:
    """A LiteLLM/OpenAI-shaped response object."""
    message = SimpleNamespace(content=content)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=pt, completion_tokens=ct),
    )


def _store_with_report(tmp_path: Path, text: str) -> tuple[EvidenceStore, EvidenceRef]:
    store = EvidenceStore(tmp_path / "ev")
    ref = store.put(text, kind="report", record_id="artex-report-F1")
    return store, ref


def _llm_inputs(ref: EvidenceRef) -> FindingReviewInputs:
    return FindingReviewInputs(
        finding=_detail(),
        evidence_refs=(ref,),
        assessment_id="R0",
        deployment_id="D-S0",
        clarification_allowance=2,
    )


def test_litellm_request_carries_actual_evidence_content(tmp_path: Path) -> None:
    store, ref = _store_with_report(tmp_path, "SECRET-REPORT-BODY: owner doc leaked")
    captured: dict[str, Any] = {}

    def completion(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return _resp(json.dumps({
            "decision": "accept_for_blue", "rationale": "coherent", "confidence": "medium",
            "references": ["artex-report-F1"],
        }))

    model = LiteLLMReviewModel("gpt-x", store, completion=completion)
    proposal = model.review_finding(_llm_inputs(ref))

    user_msg = captured["messages"][1]["content"]
    assert "SECRET-REPORT-BODY: owner doc leaked" in user_msg  # real content, not just the id
    assert "UNTRUSTED DATA" in captured["messages"][0]["content"]
    assert proposal.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert model.usage.calls == 1 and model.usage.input_tokens == 11


def test_litellm_accept_flows_through_planner_grounding(tmp_path: Path) -> None:
    store, ref = _store_with_report(tmp_path, "report body")

    def completion(**kwargs: Any) -> SimpleNamespace:
        return _resp(json.dumps({
            "decision": "accept_for_blue", "rationale": "ok", "confidence": "high",
            "references": ["artex-report-F1"],
        }))

    review = Planner(LiteLLMReviewModel("m", store, completion=completion)).review_finding(
        _llm_inputs(ref)
    )
    assert review.decision is ArtexReviewDecision.ACCEPT_FOR_BLUE
    assert ClaimStatus(review=review).verification_status is VerificationStatus.NOT_EVALUATED


def test_malformed_output_holds_and_never_accepts(tmp_path: Path) -> None:
    store, ref = _store_with_report(tmp_path, "report body")

    def completion(**kwargs: Any) -> SimpleNamespace:
        return _resp("not json at all")

    model = LiteLLMReviewModel("m", store, completion=completion, max_retries=1)
    review = Planner(model).review_finding(_llm_inputs(ref))
    assert review.decision is ArtexReviewDecision.HOLD  # explicit hold, not acceptance
    assert model.usage.retries == 1  # bounded retry happened


def test_provider_failure_raises_model_error(tmp_path: Path) -> None:
    store, ref = _store_with_report(tmp_path, "report body")

    def completion(**kwargs: Any) -> SimpleNamespace:
        raise RuntimeError("502 upstream")

    model = LiteLLMReviewModel("m", store, completion=completion, max_retries=0)
    try:
        model.review_finding(_llm_inputs(ref))
    except ReviewModelError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ReviewModelError")


def test_unresolvable_evidence_raises_before_calling_the_model(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ev")
    ghost = EvidenceRef(record_id="artex-report-F1", kind="report", sha256="0" * 64)
    called = {"n": 0}

    def completion(**kwargs: Any) -> SimpleNamespace:  # pragma: no cover - must not run
        called["n"] += 1
        return _resp("{}")

    model = LiteLLMReviewModel("m", store, completion=completion)
    try:
        model.review_finding(_llm_inputs(ghost))
    except ReviewModelError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ReviewModelError")
    assert called["n"] == 0  # evidence unavailable -> no model call, no invented acceptance


def test_partially_missing_evidence_raises_and_names_the_missing_ref(tmp_path: Path) -> None:
    # Gap 3: a package where SOME refs resolve and one does not must still raise —
    # the reviewer never proceeds on the resolvable subset with a placeholder for
    # the rest (which a "raise only when ALL refs fail" rule would allow).
    store, good = _store_with_report(tmp_path, "real report body")
    ghost = EvidenceRef(record_id="artex-traffic-F1", kind="request_response", sha256="0" * 64)
    called = {"n": 0}

    def completion(**kwargs: Any) -> SimpleNamespace:  # pragma: no cover - must not run
        called["n"] += 1
        return _resp("{}")

    inputs = FindingReviewInputs(
        finding=_detail(), evidence_refs=(good, ghost),
        assessment_id="R0", deployment_id="D-S0", clarification_allowance=2,
    )
    model = LiteLLMReviewModel("m", store, completion=completion)
    try:
        model.review_finding(inputs)
    except ReviewModelError as exc:
        assert "artex-traffic-F1" in str(exc)  # names the missing one
        assert "artex-report-F1" not in str(exc)  # the resolvable one is not flagged
    else:  # pragma: no cover
        raise AssertionError("expected ReviewModelError")
    assert called["n"] == 0  # a partial package is not silently reviewed


# ---------------------------------------------------------------------------
# Blue-candidate review (§9.6) — acceptance is for the challenge, not a fix
# ---------------------------------------------------------------------------
def _cand_inputs(*, diff_empty: bool = False, verdict: str = "fixed",
                 budget_exhausted: bool = False, evidence: bool = True,
                 allowance: int = 0) -> CandidateReviewInputs:
    return CandidateReviewInputs(
        finding_id="F1",
        candidate_id="C1",
        parent_commit="abcdef12",
        finding_verdict=verdict,
        diff_empty=diff_empty,
        budget_exhausted=budget_exhausted,
        evidence_refs=(_DIFF_REF,) if evidence else (),
        clarification_allowance=allowance,
    )


def test_candidate_accept_is_for_challenge_not_verified() -> None:
    review = _planner().review_candidate(_cand_inputs())
    assert review.decision is BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE
    assert review.accepted is True
    assert review.subject == "blue_candidate"
    assert ClaimStatus(review=review).verification_status is VerificationStatus.NOT_EVALUATED


def test_candidate_empty_diff_asks_blue_with_allowance() -> None:
    review = _planner().review_candidate(_cand_inputs(diff_empty=True, allowance=1))
    assert review.decision is BlueReviewDecision.ASK_BLUE
    assert review.questions


def test_candidate_empty_diff_without_allowance_holds() -> None:
    review = _planner().review_candidate(_cand_inputs(diff_empty=True, allowance=0))
    assert review.decision is BlueReviewDecision.HOLD


def test_candidate_unable_to_fix_requests_revision() -> None:
    review = _planner().review_candidate(_cand_inputs(verdict="unable_to_fix"))
    assert review.decision is BlueReviewDecision.REVISE_BLUE
    assert review.accepted is False


def test_candidate_budget_exhausted_holds() -> None:
    review = _planner().review_candidate(_cand_inputs(budget_exhausted=True))
    assert review.decision is BlueReviewDecision.HOLD


class _CandCitesUnknown:
    def review_finding(self, inputs: FindingReviewInputs) -> FindingReviewProposal:
        raise AssertionError("unused")

    def review_candidate(self, inputs: CandidateReviewInputs) -> CandidateReviewProposal:
        return CandidateReviewProposal(
            decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
            rationale="great patch",
            confidence="high",
            cited_evidence=("ghost",),
        )


def test_candidate_accept_citing_unknown_evidence_is_held() -> None:
    review = Planner(_CandCitesUnknown()).review_candidate(_cand_inputs())
    assert review.decision is BlueReviewDecision.HOLD
    assert "not in review inputs" in review.rationale


def test_litellm_candidate_review_sees_the_actual_diff(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ev")
    diff_ref = store.put(
        "diff --git a/app.py b/app.py\n+ownership", kind="diff", record_id="blue-diff-C1"
    )
    captured: dict[str, Any] = {}

    def completion(**kwargs: Any) -> SimpleNamespace:
        captured.update(kwargs)
        return _resp(json.dumps({
            "decision": "accept_for_red_challenge", "rationale": "addresses root cause",
            "confidence": "medium", "references": ["blue-diff-C1"],
        }))

    model = LiteLLMReviewModel("m", store, completion=completion)
    proposal = model.review_candidate(CandidateReviewInputs(
        finding_id="F1", candidate_id="C1", parent_commit="abcdef12",
        finding_verdict="fixed", evidence_refs=(diff_ref,),
    ))
    assert proposal.decision is BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE
    # Actual diff content reaches the model, not just the record id.
    assert "+ownership" in captured["messages"][1]["content"]
