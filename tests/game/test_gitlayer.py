"""R02 git layer: accepted vs provisional source, selection, rollback."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from ares.game.gitlayer import GitError, GitLayer

_ID = ("-c", "user.name=t", "-c", "user.email=t@localhost")


def _run(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607 - fixed git in a test helper
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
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


@pytest.fixture
def layer(tmp_path: Path) -> GitLayer:
    gl = GitLayer(_repo(tmp_path), tmp_path / "run", "run1")
    gl.start()
    yield gl
    gl.finish()


def test_start_sets_accepted_to_base(layer: GitLayer) -> None:
    assert layer.accepted_commit == layer.base_commit
    assert layer.head == layer.base_commit


def test_workspace_is_a_standalone_repo_of_the_accepted_source(layer: GitLayer) -> None:
    ws = layer.workspace()
    assert (ws / "app.py").read_text() == "x = 1\n"
    assert (ws / ".git").exists()


def test_strip_untracked_tests_removes_only_new_tests(layer: GitLayer) -> None:
    # ADR-0024 Gate-1: a Blue-ADDED (untracked) test under src/test/ is stripped,
    # but a source change and any tracked file are kept.
    layer.candidate_base()
    (layer.worktree / "app.py").write_text("x = 2  # fix\n")  # tracked source edit
    tdir = layer.worktree / "src" / "test" / "java"
    tdir.mkdir(parents=True)
    (tdir / "BogusTest.java").write_text("// references a hallucinated API\n")
    stripped = layer.strip_untracked_tests()
    assert any("BogusTest.java" in s for s in stripped)
    assert not (tdir / "BogusTest.java").exists()
    assert (layer.worktree / "app.py").read_text() == "x = 2  # fix\n"  # source edit kept


def test_provisional_commit_moves_head_not_accepted(layer: GitLayer) -> None:
    (layer.worktree / "app.py").write_text("x = 2\n")
    diff = layer.provisional_diff()
    assert "x = 2" in diff
    commit = layer.commit_candidate("blue fix")
    assert layer.head == commit
    assert layer.accepted_commit == layer.base_commit  # NOT advanced


def test_accept_advances_the_selected_source(layer: GitLayer) -> None:
    (layer.worktree / "app.py").write_text("x = 2\n")
    commit = layer.commit_candidate("blue fix")
    layer.accept(commit)
    assert layer.accepted_commit == commit


def test_rollback_discards_the_provisional_candidate(layer: GitLayer) -> None:
    (layer.worktree / "app.py").write_text("x = 2\n")
    layer.commit_candidate("blue fix")
    layer.rollback_to_accepted()
    assert layer.head == layer.accepted_commit
    assert (layer.worktree / "app.py").read_text() == "x = 1\n"


def test_apply_round_trips_a_diff(layer: GitLayer) -> None:
    (layer.worktree / "app.py").write_text("x = 2\n")
    diff = layer.provisional_diff()
    layer.rollback_to_accepted()
    assert layer.apply(diff) is True
    assert (layer.worktree / "app.py").read_text() == "x = 2\n"
    assert layer.apply("not a diff") is False


def test_accept_refuses_a_non_descendant(layer: GitLayer) -> None:
    # Advance the accepted source, then try to accept its ancestor (the base):
    # a selection may only ever move the accepted source forward.
    (layer.worktree / "app.py").write_text("x = 2\n")
    first = layer.commit_candidate("fix one")
    layer.accept(first)
    with pytest.raises(GitError):
        layer.accept(layer.base_commit)  # base is an ancestor of accepted, not a descendant


def test_tree_hash_is_stable_per_commit_and_differs_across_commits(layer: GitLayer) -> None:
    base_hash = layer.tree_sha256(layer.base_commit)
    assert base_hash == layer.tree_sha256(layer.base_commit)
    (layer.worktree / "app.py").write_text("x = 2\n")
    commit = layer.commit_candidate("blue fix")
    assert layer.tree_sha256(commit) != base_hash
    assert len(base_hash) == 64
