"""Offline tests for the live GitHub-CI feedback collaborators.

The subprocess runner, git layer, and Blue adapter are all injected — no gh, no git,
no network, no LLM.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from ares.live import ci_feedback


def _cp(stdout: str = "", returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["gh"], returncode=returncode,
                                       stdout=stdout, stderr=stderr)


# -- poller -----------------------------------------------------------------


def test_poller_reports_pass() -> None:
    runner = lambda _argv: _cp('[{"name":"build","bucket":"pass"}]')  # noqa: E731
    status = ci_feedback.gh_ci_poller("o/r", runner=runner)(7)
    assert status.state == "pass"


def test_poller_reports_pending_when_no_checks() -> None:
    runner = lambda _argv: _cp("[]")  # noqa: E731
    assert ci_feedback.gh_ci_poller("o/r", runner=runner)(7).state == "pending"


def test_poller_reports_pending_on_gh_nonzero_no_checks() -> None:
    runner = lambda _argv: _cp(returncode=1, stderr="no checks reported on the 'main-ARES' branch")  # noqa: E731
    assert ci_feedback.gh_ci_poller("o/r", runner=runner)(7).state == "pending"


def test_poller_reports_fail_with_log_tail() -> None:
    def runner(argv: list[str]) -> subprocess.CompletedProcess:
        if argv[1:3] == ["pr", "checks"]:
            return _cp('[{"name":"test","bucket":"fail","link":'
                       '"https://github.com/o/r/actions/runs/555/job/1"}]')
        assert argv[1:4] == ["run", "view", "555"]
        return _cp("line1\nBUILD FAILURE\nline3")

    status = ci_feedback.gh_ci_poller("o/r", runner=runner)(7)
    assert status.state == "fail" and "BUILD FAILURE" in status.log


def test_poller_unknown_on_bad_json() -> None:
    runner = lambda _argv: _cp("not json")  # noqa: E731
    assert ci_feedback.gh_ci_poller("o/r", runner=runner)(7).state == "unknown"


# -- Blue CI fixer ----------------------------------------------------------


class _FakeGit:
    def __init__(self) -> None:
        self.repo = Path("/app")
        self.accepted: list[str] = []
        self.committed = False
        self.rolled_back = False
        self.stripped = False

    def accept(self, commit: str) -> None:
        self.accepted.append(commit)

    def workspace(self, commit: str) -> Path:
        return Path("/ws") / commit[:8]

    def candidate_base(self) -> None: ...

    def apply(self, diff: str) -> bool:
        return bool(diff.strip())

    def strip_untracked_tests(self) -> tuple[str, ...]:
        self.stripped = True
        return ()

    def commit_candidate(self, message: str) -> str:
        self.committed = True
        return "c" * 40

    def rollback_to_accepted(self) -> None:
        self.rolled_back = True


def _blue_adapter(diff: str):
    candidate = SimpleNamespace(diff_empty=not diff.strip(), result=SimpleNamespace(diff=diff))
    return SimpleNamespace(remediate=lambda *a, **k: candidate)


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def record_event(self, action: str, *, payload: dict | None = None, refs=()) -> None:
        self.events.append((action, payload or {}))


def test_blue_ci_fixer_fixes_and_force_pushes() -> None:
    git = _FakeGit()
    pushes: list[list[str]] = []

    def runner(argv: list[str]) -> subprocess.CompletedProcess:
        pushes.append(argv)
        return _cp(returncode=0)

    fix = ci_feedback.make_blue_ci_fixer(
        git=git, blue_adapter=_blue_adapter("diff --git a b\n+fix"),
        task_budget=object(), journal=_Journal(), head_branch="main-ARES", runner=runner)
    new_head = fix({"pr": 7, "head_commit": "b" * 40, "finding_id": "R-5", "ci_log": "boom"})
    assert new_head == "c" * 40 and git.committed and git.stripped
    assert git.accepted == ["b" * 40, "c" * 40]  # advance to PR head, then to the new fix
    push = pushes[-1]
    assert push[:2] == ["git", "-C"] and "push" in push
    assert any("--force-with-lease=refs/heads/main-ARES:" + "b" * 40 in a for a in push)


def test_blue_ci_fixer_returns_none_on_empty_diff() -> None:
    j = _Journal()
    fix = ci_feedback.make_blue_ci_fixer(
        git=_FakeGit(), blue_adapter=_blue_adapter(""), task_budget=object(),
        journal=j, head_branch="main-ARES", runner=lambda _a: _cp())
    assert fix({"head_commit": "b" * 40, "finding_id": "R-5", "ci_log": ""}) is None
    assert any(a == "ci_blue_fix_empty" for a, _ in j.events)


def test_blue_ci_fixer_returns_none_when_push_fails() -> None:
    j = _Journal()
    runner = lambda _a: _cp(returncode=1, stderr="rejected")  # noqa: E731
    fix = ci_feedback.make_blue_ci_fixer(
        git=_FakeGit(), blue_adapter=_blue_adapter("diff\n+x"), task_budget=object(),
        journal=j, head_branch="main-ARES", runner=runner)
    assert fix({"head_commit": "b" * 40, "finding_id": "R-5", "ci_log": ""}) is None
    assert any(a == "ci_blue_fix_error" for a, _ in j.events)
