"""Tests for the scope-guarded command runner."""

import logging

import pytest

from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner, ToolResult


def test_in_scope_command_runs() -> None:
    res = GuardedRunner().run("echo hello-ares", target="127.0.0.1", timeout=30)
    assert isinstance(res, ToolResult)
    assert res.returncode == 0
    assert "hello-ares" in res.stdout


def test_out_of_scope_is_refused_before_spawn() -> None:
    # The command would print if it ran; the guard must raise before any spawn.
    with pytest.raises(ScopeError):
        GuardedRunner().run("echo should-not-run", target="evil.example.com")


def test_command_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="ares.tooling.runner"):
        GuardedRunner().run("echo hi", target="127.0.0.1", timeout=30)
    assert any(
        "run_command" in r.message and "127.0.0.1" in r.message for r in caplog.records
    )
