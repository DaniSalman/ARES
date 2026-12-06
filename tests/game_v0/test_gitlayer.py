"""The git layer: a game branch in its own worktree; the starting branch never moves."""

from __future__ import annotations

from ares.game_v0.adapters import workspace_diff
from ares.game_v0.gitlayer import GitLayer

from .conftest import app_source, git


def _fix_diff(layer: GitLayer, doc: str = "owner") -> str:
    workspace = layer.workspace()
    (workspace / "app.py").write_text(app_source(doc=doc))
    return workspace_diff(workspace)


def test_game_branch_is_created_and_the_starting_branch_does_not_move(repo, run_dir):
    before = git(repo, "rev-parse", "feature-x")
    layer = GitLayer(repo, run_dir, "t1")
    layer.start()
    assert layer.apply(_fix_diff(layer))
    commit = layer.commit("ares(blue): fix doc-idor (idor), round 1")
    layer.finish()

    assert git(repo, "rev-parse", "feature-x") == before
    assert git(repo, "rev-parse", "--abbrev-ref", "HEAD") == "feature-x"
    assert git(repo, "status", "--porcelain") == ""
    assert git(repo, "rev-parse", "ares/game_v0/t1") == commit
    assert git(repo, "rev-list", "--count", f"{before}..ares/game_v0/t1") == "1"


def test_discarded_diff_leaves_no_trace(repo, run_dir):
    layer = GitLayer(repo, run_dir, "t1")
    layer.start()
    tip = layer.head
    assert layer.apply(_fix_diff(layer, doc="deny_all"))
    layer.discard()
    assert layer.head == tip
    assert git(layer.worktree, "status", "--porcelain") == ""
    layer.finish()


def test_a_diff_that_does_not_apply_changes_nothing(repo, run_dir):
    layer = GitLayer(repo, run_dir, "t1")
    layer.start()
    bad = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-no such line\n+x\n"
    assert layer.apply(bad) is False
    assert layer.apply("") is False
    assert git(layer.worktree, "status", "--porcelain") == ""
    layer.finish()


def test_workspace_holds_tracked_files_only(repo, run_dir):
    (repo / "secret-exploit.txt").write_text("untracked: must not reach Blue")
    layer = GitLayer(repo, run_dir, "t1")
    layer.start()
    workspace = layer.workspace()
    assert (workspace / "app.py").exists()
    assert not (workspace / "secret-exploit.txt").exists()
    layer.finish()


def test_regression_tests_are_one_commit_for_fixed_findings_only(repo, run_dir):
    layer = GitLayer(repo, run_dir, "t1")
    layer.start()
    assert layer.add_regression_tests({}) is None
    commit = layer.add_regression_tests({"doc-idor": "#!/bin/sh\nexit 1\n"})
    files = git(repo, "show", "--name-only", "--format=", commit).splitlines()
    assert sorted(files) == ["tests/security/exploits/doc-idor", "tests/security/run.sh"]
    layer.finish()
