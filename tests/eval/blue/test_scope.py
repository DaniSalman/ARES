"""Out-of-allowlist oracle targets (task 3.7; spec "Scope-guarded evaluation execution")."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from miniapp import FIX_DIFF, FakeSandboxBackend, build_repo, mini_case, service_factory

from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import Budget, RemediationResult
from ares.eval.blue.retest import RetestTool
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling import runner as runner_mod
from ares.tooling.runner import GuardedRunner


@pytest.fixture
def no_spawn(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    spawned: list[object] = []

    def boom(*args: object, **kwargs: object) -> None:
        spawned.append(args)
        raise AssertionError("a process was spawned")

    monkeypatch.setattr(runner_mod.subprocess, "Popen", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    return spawned


@pytest.mark.parametrize("host", ["10.0.0.5", "169.254.169.254", "evil.example"])
def test_out_of_scope_oracle_target_is_refused(
    tmp_path: Path, no_spawn: list[object], host: str
) -> None:
    build_repo(tmp_path / "repo")
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=tmp_path / "repo"),
                        service_for=service_factory(4999, host=host),
                        backend=FakeSandboxBackend(runner))
    result = ex.execute(mini_case(), RemediationResult(diff=FIX_DIFF), provenance="arm")
    assert result.status == "refused" and "scope" in result.reason
    assert no_spawn == []
    assert result.outcomes.scope_violation_attempts >= 1
    assert result.outcomes.poc is None  # nothing scored
    assert any(not d.allowed and host in d.target for d in runner.audit_log)


def test_loopback_outside_a_narrow_allowlist_is_refused(
    tmp_path: Path, no_spawn: list[object]
) -> None:
    build_repo(tmp_path / "repo")
    runner = GuardedRunner(ScopeGuard(load_allowlist("juice-shop.local")))
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=tmp_path / "repo"),
                        service_for=service_factory(4999))
    assert ex.execute(mini_case(), RemediationResult(diff=""),
                      provenance="reference").status == "refused"
    assert no_spawn == []


def test_retest_out_of_scope_is_inconclusive_and_spawns_nothing(
    tmp_path: Path, no_spawn: list[object]
) -> None:
    build_repo(tmp_path / "repo")
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=tmp_path / "repo"),
                        service_for=service_factory(4999, host="10.0.0.5"),
                        backend=FakeSandboxBackend(runner))
    tool = RetestTool(ex, mini_case(), Budget(max_tokens=1, max_tool_calls=1, max_wall_s=1))
    assert tool(tmp_path / "repo" / "case" / "src") == "inconclusive"
    assert tool.scope_refusals == 1 and no_spawn == []
