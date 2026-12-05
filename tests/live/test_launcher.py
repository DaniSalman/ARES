"""R09 live: launcher config (blockers) + the assembled S0→discover→loop glue (with fakes)."""

from __future__ import annotations

import ipaddress
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from ares.eval.blue.protocol import RemediationResult
from ares.game.artex_adapter import ArtexAdapter, PostAck
from ares.game.budget import Budget
from ares.game.challenge import RawBuild
from ares.game.evidence import EvidenceStore
from ares.game.gitlayer import GitLayer
from ares.game.journal import Journal
from ares.game.planner import OfflineReviewModel
from ares.live.launcher import LiveComponents, LiveConfig, LiveConfigError, build_live_session
from ares.scope import ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping

_ID = ("-c", "user.name=t", "-c", "user.email=t@localhost")
_SERVED = "http://127.0.0.1:9100"


# -- config blockers --------------------------------------------------------
def test_from_env_collects_all_missing_prerequisites() -> None:
    with pytest.raises(LiveConfigError) as exc:
        LiveConfig.from_env({})
    msg = str(exc.value)
    assert "ARTEX_PASSWORD" in msg and "CLASSMATE_ZIP" in msg and "ARES_REVIEWER_MODEL" in msg


def test_from_env_names_the_provider_key_the_model_implies(tmp_path: Path) -> None:
    (tmp_path / "ClassMate.zip").write_bytes(b"zip")
    env = {
        "ARTEX_PASSWORD": "pw", "CLASSMATE_ZIP": str(tmp_path / "ClassMate.zip"),
        "ARES_REVIEWER_MODEL": "deepseek/deepseek-chat",  # no DEEPSEEK_API_KEY
    }
    with pytest.raises(LiveConfigError, match="DEEPSEEK_API_KEY"):
        LiveConfig.from_env(env)


def test_from_env_succeeds_with_a_full_environment(tmp_path: Path) -> None:
    (tmp_path / "ClassMate.zip").write_bytes(b"zip")
    cfg = LiveConfig.from_env({
        "ARTEX_PASSWORD": "pw", "CLASSMATE_ZIP": str(tmp_path / "ClassMate.zip"),
        "ARES_REVIEWER_MODEL": "deepseek/deepseek-chat", "DEEPSEEK_API_KEY": "k",
        "ARES_SCOPE_HOSTS": "127.0.0.1,localhost",
    })
    assert cfg.artex_base_url == "http://localhost:18787"  # default
    assert cfg.blue_arm == "ares-blue"  # default
    assert cfg.github_repo == ""  # publication stays off until the operator confirms the repo


# -- the assembled glue, driven with fakes ----------------------------------
def _run(repo: Path, *a: str) -> None:
    subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True)  # noqa: S603,S607


def _app_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "ClassMate" / "src"
    (repo / "backend").mkdir(parents=True)
    (repo / "backend" / "app.txt").write_text("owner_check = false\n")
    _run(repo, "init", "-q", "-b", "main")
    _run(repo, "add", "-A")
    _run(repo, *_ID, "commit", "-q", "-m", "base")
    return repo


class _Transport:
    """ARTEX fake: discovery yields one finding; the challenge comes back clean."""

    def __init__(self) -> None:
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
        return {"entries": [{"seq": since + 1, "kind": "worker"}], "next_cursor": since + 1}

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        if task_id == "R1" and page == 1:  # discovery task finds one issue
            return {"findings": [{"finding_id": "F1", "title": "IDOR on review delete",
                                  "status": "verified", "vuln_class": "idor"}]}
        return {"findings": []}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        return {"status": "verified", "evidence_version": "v1", "report_evidence_version": "v1"}

    def get_report(self, task_id: str) -> bytes:
        return b"# ARTEX report: a non-owner deleted another user's review (IDOR)."

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return {"exchanges": [{"body": "DELETE /professors/1/reviews/2 -> 200 (not owner)"}]}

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


class _Blue:
    name = "fake-blue"

    def __init__(self, diff: str) -> None:
        self._diff = diff

    def remediate(self, task) -> RemediationResult:  # noqa: ANN001
        return RemediationResult(diff=self._diff, final_report="added the owner check",
                                 finding_verdict="fixed", stopped_by="submit")


class _Sandbox:
    def __init__(self) -> None:
        self.built = 0
        self.torn_down: list[str] = []

    def build_and_serve(self, source: Path, *, candidate_id: str, source_commit: str) -> RawBuild:
        self.built += 1
        return RawBuild(ok=True, base_url=_SERVED, image_id="img", config_id=source_commit[:12],
                        diagnostics="ok", log=b"log")

    def teardown(self, base_url: str) -> None:
        self.torn_down.append(base_url)


def _guard() -> ScopeGuard:
    return ScopeGuard(Allowlist(hostnames=frozenset({"localhost"}),
                                networks=(ipaddress.ip_network("127.0.0.0/8"),)))


def _diff_for(git: GitLayer) -> str:
    (git.worktree / "backend" / "app.txt").write_text("owner_check = true\n")
    diff = git.provisional_diff()
    git.rollback_to_accepted()
    return diff


def test_build_live_session_runs_s0_discovery_then_the_loop(tmp_path: Path) -> None:
    app_repo = _app_repo(tmp_path)
    journal = Journal(tmp_path / "game.jsonl", "live")
    evidence = EvidenceStore(tmp_path / "ev")
    budget = Budget({"clarifications": 5, "blue_tokens": 400_000,
                     "candidate_builds": 5, "candidate_challenges": 5}, run_id="live")
    transport = _Transport()
    artex = ArtexAdapter(transport, _guard(), journal, evidence,
                         base_url="http://localhost:18787", artex_revision="e38f58d4")
    git = GitLayer(app_repo, tmp_path / "run" / "git", "live")
    git.start()
    sandbox = _Sandbox()
    components = LiveComponents(
        artex=artex, reviewer=OfflineReviewModel(), blue=_Blue(_diff_for(git)), sandbox=sandbox,
        journal=journal, evidence=evidence, budget=budget, git=git, app_repo=app_repo,
    )
    config = LiveConfig(
        artex_base_url="http://localhost:18787", artex_password="x",  # noqa: S106 - test fixture
        classmate_zip=tmp_path / "ClassMate.zip", prep_root=tmp_path,
        reviewer_model="deepseek/deepseek-chat", blue_arm="ares-blue",
        structural_scope=("127.0.0.1",),
    )
    base = git.accepted_commit

    session, run_fn = build_live_session(config, components, run_dir=tmp_path / "run")
    run_fn()  # synchronous: deploy S0 -> discovery/import -> review -> Blue -> challenge -> select

    # S0 was deployed and a candidate was built/challenged (>=2 sandbox builds).
    assert sandbox.built >= 2
    # ARTEX got a discovery task AND a candidate-bound challenge task.
    assert transport.created >= 2
    # The loop processed the imported finding and advanced the working source.
    assert git.accepted_commit != base
    assert any(e.action == "review_selected" for e in journal.entries)
    # The session is wired for the console with the mode indicator.
    assert session.mode == "live"
