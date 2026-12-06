"""R07 challenge controller: build → candidate-bound challenge → review-first continuation."""

from __future__ import annotations

import hashlib
import ipaddress
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ares.eval.blue.protocol import RemediationResult
from ares.game.artex_adapter import ArtexAdapter, PostAck
from ares.game.blue_adapter import BlueCandidate
from ares.game.budget import Budget
from ares.game.challenge import ChallengeController, ChallengeStage, RawBuild
from ares.game.contracts import (
    AcceptanceKind,
    BlueReviewDecision,
    Provenance,
    VerificationStatus,
)
from ares.game.evidence import EvidenceStore
from ares.game.gitlayer import GitLayer
from ares.game.journal import Journal
from ares.game.planner import (
    CandidateReviewProposal,
    FindingReviewProposal,
    OfflineReviewModel,
    Planner,
)
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ares.game.planner import CandidateReviewInputs, FindingReviewInputs

_ID = ("-c", "user.name=t", "-c", "user.email=t@localhost")
_ARTEX = "http://localhost:18787"


# -- fixtures and fakes -----------------------------------------------------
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


class FakeSandbox:
    """A build/serve seam that records calls and serves at a configurable URL."""

    def __init__(self, *, ok: bool = True, base_url: str = "http://127.0.0.1:9000") -> None:
        self._ok = ok
        self._base_url = base_url
        self.built = 0
        self.torn_down: list[str] = []

    def build_and_serve(self, source: Path, *, candidate_id: str, source_commit: str) -> RawBuild:
        self.built += 1
        return RawBuild(
            ok=self._ok,
            base_url=self._base_url if self._ok else None,
            image_id="img-1" if self._ok else None,
            config_id="cfg-1",
            diagnostics="built ok" if self._ok else "build failed: compile error",
            log=b"=== candidate build log ===",
        )

    def teardown(self, base_url: str) -> None:
        self.torn_down.append(base_url)


class ChallengeTransport:
    """A candidate-bound challenge whose turn completes; findings are configurable."""

    def __init__(self, findings: Sequence[Mapping[str, object]] = ()) -> None:
        self._findings = list(findings)
        self.created = 0
        self.chat_calls = 0
        self.created_targets: list[str] = []

    def get_config(self) -> Mapping[str, object]:
        return {}

    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.created += 1
        self.created_targets.append(str(payload.get("target")))
        return {"task_id": "R1"}

    def get_task(self, task_id: str) -> Mapping[str, object]:
        return {"status": "running", "in_flight": True}

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        return {}

    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        return {"entries": [{"seq": since + 1, "kind": "worker",
                             "note": "rechecked the original behaviour"}],
                "next_cursor": since + 1}

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return {"findings": self._findings if page == 1 else []}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        return {"status": "reported"}

    def get_report(self, task_id: str) -> bytes:
        return b"# challenge report: original behaviour now blocked; owner access still works"

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return {"exchanges": [{"body": "GET /download?id=2 -> 403 Forbidden"}]}

    def post_chat(self, task_id: str, message: str) -> PostAck:
        self.chat_calls += 1
        return PostAck(status=202, body={"conversation_id": "CC1"})

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        return {"turn_complete": True, "busy": False}

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return PostAck(status=202, body={})

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return {"retests": []}

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        return {}


class _PrePostModel:
    """Accepts for challenge first, then returns a scripted post-challenge decision."""

    def __init__(self, post: BlueReviewDecision) -> None:
        self._post = post
        self.calls = 0

    def review_finding(  # pragma: no cover - the challenge controller only reviews candidates
        self, inputs: FindingReviewInputs
    ) -> FindingReviewProposal:
        raise NotImplementedError

    def review_candidate(self, inputs: CandidateReviewInputs) -> CandidateReviewProposal:
        self.calls += 1
        ref_ids = tuple(r.record_id for r in inputs.evidence_refs)
        if self.calls == 1:
            return CandidateReviewProposal(
                decision=BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE,
                rationale="credible diff; build and challenge", confidence="medium",
                cited_evidence=ref_ids,
            )
        questions = (
            ("Explain why the preview route still bypasses ownership.",)
            if self._post is BlueReviewDecision.REVISE_BLUE
            else ()
        )
        return CandidateReviewProposal(
            decision=self._post, rationale="post-challenge decision", confidence="medium",
            cited_evidence=ref_ids[:1], questions=questions,
        )


def _guard() -> ScopeGuard:
    return ScopeGuard(Allowlist(
        hostnames=frozenset({"localhost"}),
        networks=(ipaddress.ip_network("127.0.0.0/8"),),
    ))


def _diff(git: GitLayer) -> str:
    (git.worktree / "app.py").write_text("x = 2\n")
    diff = git.provisional_diff()
    git.rollback_to_accepted()
    return diff


def _candidate(
    evidence: EvidenceStore, *, parent: str, diff: str,
    verdict: str | None = "fixed", budget_exhausted: bool = False,
) -> BlueCandidate:
    diff_sha = hashlib.sha256(diff.encode("utf-8")).hexdigest()
    cid = f"cand-{parent[:8]}-{diff_sha[:8]}"
    result = RemediationResult(
        diff=diff, final_report="enforced document ownership on the download route",
        finding_verdict=verdict, budget_exhausted=budget_exhausted, stopped_by="submit",
    )
    diff_ref = evidence.put(diff or "(empty)", kind="diff", record_id=f"blue-diff-{cid}")
    report_ref = evidence.put("blue repair report", kind="report", record_id=f"blue-report-{cid}")
    return BlueCandidate(
        candidate_id=cid, finding_id="F1", parent_commit=parent, attempt=1, result=result,
        brief_digest=hashlib.sha256(b"brief").hexdigest(), diff_ref=diff_ref, report_ref=report_ref,
        provenance=Provenance(recorded_by="blue", recorded_at=datetime.now(UTC)),
    )


class _Harness:
    def __init__(self, git: GitLayer, controller: ChallengeController, journal: Journal,
                 budget: Budget, evidence: EvidenceStore, builder: FakeSandbox,
                 transport: ChallengeTransport) -> None:
        self.git = git
        self.controller = controller
        self.journal = journal
        self.budget = budget
        self.evidence = evidence
        self.builder = builder
        self.transport = transport


def _setup(tmp_path: Path, *, builder: FakeSandbox, model: object,
           transport: ChallengeTransport) -> _Harness:
    git = GitLayer(_repo(tmp_path), tmp_path / "run", "run1")
    git.start()
    journal = Journal(tmp_path / "game.jsonl", "run1")
    evidence = EvidenceStore(tmp_path / "ev")
    budget = Budget({"candidate_builds": 5, "candidate_challenges": 5}, run_id="run1")
    artex = ArtexAdapter(
        transport, _guard(), journal, evidence, base_url=_ARTEX, artex_revision="e38f58d4",
    )
    controller = ChallengeController(
        Planner(model), artex, git, journal, budget, evidence, builder,  # type: ignore[arg-type]
    )
    return _Harness(git, controller, journal, budget, evidence, builder, transport)


def _orig(evidence: EvidenceStore) -> tuple:
    return (evidence.put("ARTEX F1: IDOR on GET /download", kind="report",
                         record_id="artex-report-F1"),)


# -- tests ------------------------------------------------------------------
def test_clean_challenge_review_selects_the_candidate(tmp_path: Path) -> None:
    builder = FakeSandbox()
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff=_diff(h.git))

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge the repair of F1",
    )

    assert outcome.selected is True
    assert outcome.stage is ChallengeStage.SELECTED
    assert outcome.decision is BlueReviewDecision.ACCEPT_FOR_RED_CHALLENGE
    # The working snapshot advanced to the candidate; the base is left behind.
    assert outcome.accepted_commit == h.git.accepted_commit != base
    # review_selected is NOT verified: the verification axis stays not_evaluated,
    # and the checks that did not run are recorded.
    assert outcome.acceptance is not None
    assert outcome.acceptance.kind is AcceptanceKind.REVIEW_SELECTED
    assert outcome.acceptance.status.verification_status is VerificationStatus.NOT_EVALUATED
    assert outcome.acceptance.missing_checks
    # It was really built and really challenged; a selected candidate is not torn down.
    assert builder.built == 1
    assert h.transport.created == 1
    assert builder.torn_down == []
    assert any(e.action == "review_selected" for e in h.journal.entries)


def test_build_failure_holds_and_leaves_the_accepted_source_untouched(tmp_path: Path) -> None:
    builder = FakeSandbox(ok=False)
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff=_diff(h.git))

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge",
    )

    assert outcome.stage is ChallengeStage.BUILD_FAILED
    assert outcome.selected is False and outcome.retry is False
    assert h.git.accepted_commit == base  # nothing was selected
    assert builder.built == 1
    assert h.transport.created == 0  # never challenged a candidate that would not run
    assert outcome.build is not None and outcome.build.ok is False


def test_post_challenge_revise_rolls_back_to_the_exact_parent(tmp_path: Path) -> None:
    builder = FakeSandbox()
    h = _setup(tmp_path, builder=builder, model=_PrePostModel(BlueReviewDecision.REVISE_BLUE),
               transport=ChallengeTransport(findings=[{"finding_id": "R1-F1", "title": "bypass"}]))
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff=_diff(h.git))

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge",
    )

    assert outcome.selected is False
    assert outcome.retry is True
    assert outcome.stage is ChallengeStage.RETRY
    assert outcome.decision is BlueReviewDecision.REVISE_BLUE
    assert h.git.accepted_commit == base  # rolled back to the exact parent
    assert (h.git.worktree / "app.py").read_text() == "x = 1\n"  # worktree restored
    assert builder.torn_down == ["http://127.0.0.1:9000"]  # candidate deployment torn down


def test_pre_review_not_accepted_never_builds_or_challenges(tmp_path: Path) -> None:
    builder = FakeSandbox()
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff="")  # empty diff -> ask_blue

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge", allowance=1,
    )

    assert outcome.stage is ChallengeStage.PRE_REVIEW_REJECTED
    assert outcome.selected is False and outcome.retry is True  # ask_blue -> back to Blue
    assert outcome.decision is BlueReviewDecision.ASK_BLUE
    assert builder.built == 0
    assert h.transport.created == 0
    assert h.git.accepted_commit == base


def test_stale_base_is_refused_without_building(tmp_path: Path) -> None:
    builder = FakeSandbox()
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent="0" * 40, diff=_diff(h.git))  # not the accepted parent

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge",
    )

    assert outcome.stage is ChallengeStage.STALE_BASE
    assert builder.built == 0
    assert h.git.accepted_commit == base


def test_out_of_scope_candidate_url_is_refused_and_rolled_back(tmp_path: Path) -> None:
    builder = FakeSandbox(base_url="http://10.0.0.5:9000")  # not in the allowlist
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff=_diff(h.git))

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("10.0.0.5",), goal="challenge",
    )

    assert outcome.stage is ChallengeStage.CHALLENGE_REJECTED
    assert outcome.selected is False
    assert h.git.accepted_commit == base  # rolled back; nothing selected
    assert builder.torn_down == ["http://10.0.0.5:9000"]  # the built service was torn down
    assert h.transport.created == 0  # the scope guard refused before any ARTEX task


def test_budget_exhausted_candidate_is_held_pre_challenge(tmp_path: Path) -> None:
    builder = FakeSandbox()
    h = _setup(tmp_path, builder=builder, model=OfflineReviewModel(),
               transport=ChallengeTransport())
    base = h.git.accepted_commit
    cand = _candidate(h.evidence, parent=base, diff=_diff(h.git), budget_exhausted=True)

    outcome = h.controller.run(
        cand, original_evidence=_orig(h.evidence),
        structural_scope=("127.0.0.1",), goal="challenge",
    )

    # Offline reviewer holds an incomplete (budget-exhausted) result before any build.
    assert outcome.stage is ChallengeStage.PRE_REVIEW_REJECTED
    assert outcome.decision is BlueReviewDecision.HOLD
    assert builder.built == 0
    assert h.git.accepted_commit == base
