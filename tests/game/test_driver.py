"""R09 end-to-end: real report → review → Blue → diff review → challenge → continuation."""

from __future__ import annotations

import ipaddress
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from ares.eval.blue.protocol import Budget as BlueTaskBudget
from ares.eval.blue.protocol import RemediationResult
from ares.game.artex_adapter import ArtexAdapter, FindingSummary, PostAck, TaskSpec
from ares.game.blue_adapter import BlueAdapter
from ares.game.budget import Budget
from ares.game.campaign import Campaign, CampaignCaps
from ares.game.challenge import ChallengeController, RawBuild
from ares.game.console import project_events
from ares.game.controller import ReviewController
from ares.game.driver import CampaignDriver, FindingWork
from ares.game.evidence import EvidenceStore
from ares.game.gitlayer import GitLayer
from ares.game.journal import Journal
from ares.game.planner import OfflineReviewModel, Planner
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

_ID = ("-c", "user.name=t", "-c", "user.email=t@localhost")
_ARTEX = "http://localhost:18787"
_SERVED = "http://127.0.0.1:9000"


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


class FullTransport:
    """An ARTEX fake serving both finding review and the candidate-bound challenge."""

    def __init__(self, *, bound: bool = True, challenge_findings: Sequence[Mapping] = ()) -> None:
        self._bound = bound
        self._challenge_findings = list(challenge_findings)
        self.created = 0

    def get_config(self) -> Mapping[str, object]:
        return {}

    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.created += 1
        return {"task_id": f"R{self.created}"}

    def get_task(self, task_id: str) -> Mapping[str, object]:
        return {"status": "running", "in_flight": True}

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        return {}

    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        return {"entries": [{"seq": since + 1, "kind": "worker", "note": "investigated"}],
                "next_cursor": since + 1}

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return {"findings": self._challenge_findings if page == 1 else []}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        if self._bound:
            return {"status": "verified", "evidence_version": "v1", "report_evidence_version": "v1"}
        return {"status": "verified"}

    def get_report(self, task_id: str) -> bytes:
        return b"# report: cross-user document read observed; see traffic."

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return {"exchanges": [{"body": "GET /download?id=2 -> 200 (other user's doc)"}]}

    def post_chat(self, task_id: str, message: str) -> PostAck:
        return PostAck(status=202, body={"conversation_id": "C1"})

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        return {"turn_complete": True, "busy": False}

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return PostAck(status=202, body={})

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return {"retests": []}

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        return {}


class FakeBlue:
    """A Blue system returning a fixed, valid diff against the accepted source."""

    name = "fake-blue"

    def __init__(self, diff: str) -> None:
        self._diff = diff

    def remediate(self, task) -> RemediationResult:  # noqa: ANN001 - RemediationTask
        return RemediationResult(
            diff=self._diff, final_report="enforced ownership on the download route",
            finding_verdict="fixed", stopped_by="submit",
        )


class FakeSandbox:
    def __init__(self) -> None:
        self.built = 0
        self.torn_down: list[str] = []

    def build_and_serve(self, source: Path, *, candidate_id: str, source_commit: str) -> RawBuild:
        self.built += 1
        return RawBuild(ok=True, base_url=_SERVED, image_id="img-1", config_id="cfg-1",
                        diagnostics="ok", log=b"build log")

    def teardown(self, base_url: str) -> None:
        self.torn_down.append(base_url)


def _guard() -> ScopeGuard:
    return ScopeGuard(Allowlist(
        hostnames=frozenset({"localhost"}),
        networks=(ipaddress.ip_network("127.0.0.0/8"),),
    ))


def _valid_diff(git: GitLayer) -> str:
    (git.worktree / "app.py").write_text("x = 2  # ownership enforced\n")
    diff = git.provisional_diff()
    git.rollback_to_accepted()
    return diff


class _Harness:
    def __init__(self, driver: CampaignDriver, git: GitLayer, journal: Journal,
                 evidence: EvidenceStore, sandbox: FakeSandbox, artex: ArtexAdapter) -> None:
        self.driver = driver
        self.git = git
        self.journal = journal
        self.evidence = evidence
        self.sandbox = sandbox
        self.artex = artex


def _harness(tmp_path: Path, transport: FullTransport) -> _Harness:
    git = GitLayer(_repo(tmp_path), tmp_path / "run", "run1")
    git.start()
    journal = Journal(tmp_path / "game.jsonl", "run1")
    evidence = EvidenceStore(tmp_path / "ev")
    budget = Budget(
        {"clarifications": 5, "blue_tokens": 100_000,
         "candidate_builds": 5, "candidate_challenges": 5},
        run_id="run1",
    )
    artex = ArtexAdapter(transport, _guard(), journal, evidence,
                         base_url=_ARTEX, artex_revision="e38f58d4")
    planner = Planner(OfflineReviewModel())
    review = ReviewController(planner, artex, journal, budget)
    blue = BlueAdapter(FakeBlue(_valid_diff(git)), journal, budget, evidence)
    sandbox = FakeSandbox()
    challenge = ChallengeController(planner, artex, git, journal, budget, evidence, sandbox)
    campaign = Campaign(git, journal, caps=CampaignCaps())
    driver = CampaignDriver(
        review, blue, challenge, campaign,
        task_budget=BlueTaskBudget(max_tokens=1000, max_tool_calls=40,
                                   max_wall_s=900, max_retest_calls=0),
        structural_scope=("127.0.0.1",), challenge_goal="challenge the repair",
        budgets=(budget,),
    )
    return _Harness(driver, git, journal, evidence, sandbox, artex)


# -- the end-to-end happy path ---------------------------------------------
def test_full_review_first_loop_selects_a_candidate(tmp_path: Path) -> None:
    transport = FullTransport(bound=True)
    h = _harness(tmp_path, transport)
    driver, git, journal, evidence, sandbox, artex = (
        h.driver, h.git, h.journal, h.evidence, h.sandbox, h.artex
    )
    base = git.accepted_commit

    # A real imported finding + its original report evidence (resolvable for Blue).
    ref = artex.create_task(TaskSpec(target="http://localhost:3000", goal="assess",
                                     structural_scope=("localhost",)), deployment_id="dep-s0")
    detail = artex.import_finding_detail(FindingSummary(finding_id="F1", title="idor"))
    report = evidence.put("ARTEX F1: cross-user document read", kind="report",
                          record_id="artex-report-F1")
    work = FindingWork(
        ref=ref, detail=detail, evidence_refs=(report,),
        intended_policy="only the owner may read a document",
        observed_violation="another user's document was readable",
        required_behavior="an owner can still read their own document",
        components=("download handler",),
    )

    report_out = driver.run([work])

    # One finding, accepted for Blue, built, challenged, and review-selected.
    assert len(report_out.dispositions) == 1
    d = report_out.dispositions[0]
    assert d.accepted_for_blue is True
    assert d.selected is True
    # The working source advanced off the base (cumulative continuation).
    assert git.accepted_commit != base
    # The campaign roll-up records a review-selected change and NO verified repair.
    s = report_out.summary
    assert len(s.review_selected) == 1
    assert s.verified_repairs == ()
    assert s.has_verified_repair is False
    assert sandbox.built == 1

    # The console projection shows the whole loop, honestly labelled.
    events = project_events(journal, artex_base_url="http://localhost:18787")
    notes = " ".join(e.get("note", "") for e in events if e.get("type") == "loop_state")
    assert "review_accepted" in notes  # the finding review
    assert "candidate-bound ARTEX challenge" in notes  # the challenge
    assert "NOT a verified or secure repair" in notes  # the selection
    logs = [e for e in events if e.get("type") == "log"]
    assert any("ARTEX assessment created" in e.get("text", "") for e in logs)

    # The qualified package is unverified and names the limits.
    pkg = driver.prepare_package(
        title="ARES review-first selection", base="main", base_commit="a" * 40,
        head="main-ARES", head_commit=git.accepted_commit, original_evidence=(report,),
    )
    assert pkg.unverified is True
    assert "NOT independently verified" in pkg.render_body()


def test_declined_finding_never_reaches_blue(tmp_path: Path) -> None:
    # An unbound finding (no evidence versions) is held by the offline reviewer with
    # no clarification allowance left — it is not sent to Blue and the source holds.
    transport = FullTransport(bound=False)
    h = _harness(tmp_path, transport)
    base = h.git.accepted_commit

    ref = h.artex.create_task(TaskSpec(target="http://localhost:3000", goal="assess",
                                       structural_scope=("localhost",)), deployment_id="dep-s0")
    detail = h.artex.import_finding_detail(FindingSummary(finding_id="F9", title="maybe"))
    report = h.evidence.put("thin report", kind="report", record_id="artex-report-F9")
    work = FindingWork(
        ref=ref, detail=detail, evidence_refs=(report,),
        intended_policy="p", observed_violation="v", required_behavior="b",
    )

    report_out = h.driver.run([work])
    d = report_out.dispositions[0]
    assert d.accepted_for_blue is False
    assert d.selected is False
    assert h.sandbox.built == 0  # Blue/build/challenge never ran
    assert h.git.accepted_commit == base  # the accepted source is untouched
