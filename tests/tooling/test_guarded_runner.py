"""GuardedRunner: scope check first, then a real subprocess (tasks 2.1-2.3)."""

import subprocess
import sys

import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner


@pytest.fixture
def runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


def test_allowed_target_spawns_process(runner: GuardedRunner) -> None:
    res = runner.run([sys.executable, "-c", "print('hello')"], target="127.0.0.1:4008")
    assert res.returncode == 0
    assert res.stdout.strip() == "hello"
    assert not res.timed_out
    assert runner.audit_log[-1].allowed


def test_disallowed_target_never_spawns(
    runner: GuardedRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("a process was spawned for an out-of-scope target")

    monkeypatch.setattr(subprocess, "Popen", boom)
    with pytest.raises(ScopeError):
        runner.run(["true"], target="evil.example")
    assert runner.audit_log[-1].allowed is False


def test_timeout_is_a_result_not_an_exception(runner: GuardedRunner) -> None:
    res = runner.run(
        [sys.executable, "-c", "import time; time.sleep(30)"], target="localhost", timeout=0.5
    )
    assert res.timed_out
    assert res.returncode == -1


def test_output_is_truncated() -> None:
    small = GuardedRunner(ScopeGuard(load_allowlist("localhost")), max_output=10)
    res = small.run([sys.executable, "-c", "print('x' * 100)"], target="localhost")
    assert res.stdout.startswith("x" * 10)
    assert "truncated" in res.stdout
