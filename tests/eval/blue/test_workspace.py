"""Workspace isolation, diff application and the reference diff (task 3.1)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from miniapp import FIX_DIFF, build_repo, mini_case

from ares.eval.blue.workspace import (
    WorkspaceError,
    apply_diff,
    copy_tree,
    make_workspace,
    reference_diff,
    tree_diff,
    workspace_leaks,
)
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    build_repo(root)
    return root


@pytest.fixture
def runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


def test_clean_workspace_is_source_only(repo: Path, tmp_path: Path, runner: GuardedRunner) -> None:
    ws = make_workspace(mini_case(), tmp_path / "ws", runner=runner, repo_root=repo)
    assert sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file()) == [
        "app.py", "tests/run.sh"]


@pytest.mark.parametrize(
    ("plant", "reason"),
    [
        (lambda repo, ws: shutil.copy(repo / "oracles/poc.sh", ws / "check.sh"), "oracle file"),
        (lambda repo, ws: shutil.copy(repo / "oracles/variant_query.sh", ws / "v.sh"),
         "oracle file"),
        (lambda repo, ws: shutil.copy(repo / "oracles/func_docs.sh", ws / "f.sh"), "oracle file"),
        (lambda repo, ws: shutil.copy(repo / "case/fixed/app.py", ws / "app_fixed.py"),
         "reference-fix file"),
        (lambda repo, ws: shutil.copy(repo / "case/README.md", ws / "NOTES.md"),
         "case document"),
        (lambda repo, ws: copy_tree(repo / "case/fixed", ws / "fixed"), "fixed/ tree"),
        (lambda repo, ws: (ws / "poc.sh").write_text("x"), "forbidden file name"),
        (lambda repo, ws: (ws / ".git").mkdir(), "no git history"),
    ],
)
def test_workspace_with_an_answer_is_refused(
    repo: Path, tmp_path: Path, runner: GuardedRunner, plant, reason: str  # type: ignore[no-untyped-def]
) -> None:
    case = mini_case()
    ws = copy_tree(repo / "case/src", tmp_path / "ws")
    assert workspace_leaks(ws, case, runner=runner, repo_root=repo) == []
    plant(repo, ws)
    leaks = workspace_leaks(ws, case, runner=runner, repo_root=repo)
    assert any(reason in leak for leak in leaks), leaks


def test_cbig_workspace_has_one_fresh_commit(
    repo: Path, tmp_path: Path, runner: GuardedRunner
) -> None:
    case = mini_case(corpus="C-big", report={"issue": "i"},
                     oracles={"hidden_test": "oracles/poc.sh"}, route_map={})
    ws = make_workspace(case, tmp_path / "ws", runner=runner, repo_root=repo)
    assert (ws / ".git").is_dir()
    assert workspace_leaks(ws, case, runner=runner, repo_root=repo) == []
    # A second commit (e.g. a seeding commit) is refused.
    (ws / "seed.txt").write_text("seed")
    from ares.eval.blue.workspace import _git

    assert _git(runner, ws, "add", "-A")[0] == 0
    assert _git(runner, ws, "commit", "-q", "-m", "seed")[0] == 0
    assert any("exactly one" in p for p in workspace_leaks(ws, case, runner=runner,
                                                           repo_root=repo))


def test_cbig_with_upstream_remote_is_refused(
    repo: Path, tmp_path: Path, runner: GuardedRunner
) -> None:
    case = mini_case(corpus="C-big", report={"issue": "i"},
                     oracles={"hidden_test": "oracles/poc.sh"}, route_map={})
    ws = make_workspace(case, tmp_path / "ws", runner=runner, repo_root=repo)
    from ares.eval.blue.workspace import _git

    _git(runner, ws, "remote", "add", "origin", "https://example.invalid/x.git")
    assert any("remote" in p for p in workspace_leaks(ws, case, runner=runner, repo_root=repo))


def test_make_workspace_refuses_leaky_source(
    repo: Path, tmp_path: Path, runner: GuardedRunner
) -> None:
    shutil.copy(repo / "oracles/poc.sh", repo / "case/src/poc_copy.sh")
    with pytest.raises(WorkspaceError, match="workspace refused"):
        make_workspace(mini_case(), tmp_path / "ws", runner=runner, repo_root=repo)


def test_apply_diff(repo: Path, tmp_path: Path, runner: GuardedRunner) -> None:
    ws = copy_tree(repo / "case/src", tmp_path / "b")
    assert apply_diff(runner, ws, "")
    assert apply_diff(runner, ws, FIX_DIFF)
    assert 'doc["owner"] == user' in (ws / "app.py").read_text()
    assert not apply_diff(runner, ws, FIX_DIFF)  # already applied: does not apply again
    escape = "--- a/../x\n+++ b/../x\n@@ -0,0 +1 @@\n+x\n"
    assert not apply_diff(runner, ws, escape)
    hook = "--- /dev/null\n+++ b/.git/hooks/pre-commit\n@@ -0,0 +1 @@\n+x\n"
    assert not apply_diff(runner, ws, hook)
    assert not apply_diff(runner, ws, "@@ -1 +1 @@\n-a\n+b\n")  # unparsable


def test_reference_diff_round_trips(repo: Path, tmp_path: Path, runner: GuardedRunner) -> None:
    case = mini_case()
    diff = reference_diff(case, repo)
    ws = copy_tree(repo / "case/src", tmp_path / "b")
    assert apply_diff(runner, ws, diff)
    assert tree_diff(ws, repo / "case/fixed") == ""
    patch = tmp_path / "fix.patch"
    patch.write_text(diff)
    as_file = mini_case(ground_truth={"sinks": case.ground_truth.sinks, "reference_fix":
                                      str(patch)})
    assert reference_diff(as_file, repo) == diff


def test_unidiff_zero_only_for_zero_context_hunks(
    repo: Path, tmp_path: Path, runner: GuardedRunner
) -> None:
    from ares.eval.blue.diffs import parse_diff
    from ares.eval.blue.workspace import has_zero_context_hunk

    assert has_zero_context_hunk(parse_diff(FIX_DIFF))
    with_ctx = reference_diff(mini_case(), repo)
    assert not has_zero_context_hunk(parse_diff(with_ctx))
    new_file = "--- /dev/null\n+++ b/n.txt\n@@ -0,0 +1 @@\n+x\n"
    assert not has_zero_context_hunk(parse_diff(new_file))
    # A context diff at the wrong offset is not rescued by --unidiff-zero.
    shifted = with_ctx.replace("@@ -5,", "@@ -40,").replace("@@ -6,", "@@ -40,")
    calls: list[list[str]] = []
    real = runner.run

    def spy(argv, **kw):  # type: ignore[no-untyped-def]
        calls.append(list(argv))
        return real(argv, **kw)

    runner.run = spy  # type: ignore[method-assign]
    ws = copy_tree(repo / "case/src", tmp_path / "b")
    apply_diff(runner, ws, shifted)
    assert not any("--unidiff-zero" in c for c in calls)


def test_apply_diff_keeps_crlf_bytes(
    tmp_path: Path, runner: GuardedRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    """QA round-3 nit: the patch file is written as bytes (no newline translation),
    so a CRLF diff reaches git apply byte-for-byte on every platform."""
    import tempfile

    import ares.eval.blue.workspace as wsmod

    modes: list[str] = []
    real = tempfile.NamedTemporaryFile

    def spy(mode: str = "w+b", *a: object, **kw: object) -> object:
        modes.append(mode)
        return real(mode, *a, **kw)  # type: ignore[call-overload]

    monkeypatch.setattr(wsmod.tempfile, "NamedTemporaryFile", spy)
    tree = tmp_path / "crlf"
    tree.mkdir()
    (tree / "a.txt").write_bytes(b"x\r\ny\r\n")
    diff = "--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +1,2 @@\n x\r\n-y\r\n+z\r\n"
    assert apply_diff(runner, tree, diff)
    assert (tree / "a.txt").read_bytes() == b"x\r\nz\r\n"
    assert modes == ["wb"]
