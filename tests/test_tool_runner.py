"""Tests for the scope-guarded tool runner (capability: tool-execution)."""

import sys

import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner


@pytest.fixture
def runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


def test_out_of_scope_refused_before_any_process(monkeypatch, runner: GuardedRunner) -> None:
    # Sentinel: if subprocess.run is ever called, fail — scope must refuse first.
    called = {"n": 0}

    def _boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("subprocess.run must not be called for an out-of-scope target")

    monkeypatch.setattr("ares.tooling.runner.subprocess.run", _boom)

    with pytest.raises(ScopeError):
        runner.run([sys.executable, "-c", "print('nope')"], target="evil.com")

    assert called["n"] == 0
    assert runner.audit_log[-1].target == "evil.com"
    assert runner.audit_log[-1].allowed is False


def test_in_scope_executes_and_captures(runner: GuardedRunner) -> None:
    res = runner.run([sys.executable, "-c", "print('hello ares')"], target="localhost")
    assert res.returncode == 0
    assert "hello ares" in res.stdout
    assert res.timed_out is False
    assert runner.audit_log[-1].allowed is True


def test_timeout_is_terminated_and_reported(runner: GuardedRunner) -> None:
    res = runner.run(
        [sys.executable, "-c", "import time; time.sleep(5)"],
        target="localhost",
        timeout=0.5,
    )
    assert res.timed_out is True


def test_output_is_truncated() -> None:
    small = GuardedRunner(ScopeGuard(load_allowlist("localhost")), max_output=50)
    res = small.run(
        [sys.executable, "-c", "print('x' * 10000)"],
        target="localhost",
    )
    assert len(res.stdout) <= 50 + len("\n...[truncated by ARES GuardedRunner]")
    assert "truncated" in res.stdout


def test_audit_log_records_allow(runner: GuardedRunner) -> None:
    runner.run([sys.executable, "-c", "pass"], target="127.0.0.1")
    decisions = [d for d in runner.audit_log if d.target == "127.0.0.1"]
    assert decisions and decisions[-1].allowed is True
