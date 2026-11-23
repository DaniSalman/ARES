"""The optional retest tool (task 3.11; scenarios "Retest leaks nothing but the verdict"
and "Retest cap reached")."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from miniapp import FIX_DIFF, FakeSandboxBackend, build_repo, free_port, mini_case, service_factory

from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import Budget, PocOutcome, RemediationTask
from ares.eval.blue.retest import RetestRefusedError, RetestTool
from ares.eval.blue.workspace import apply_diff
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="curl not available")
BUDGET = Budget(max_tokens=1000, max_tool_calls=50, max_wall_s=60, max_retest_calls=2)


@pytest.fixture
def setup(tmp_path: Path) -> tuple[OracleExecutor, Path]:
    repo = tmp_path / "repo"
    build_repo(repo)
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo,
                                               poc_timeout_s=20),
                        service_for=service_factory(free_port()),
                        backend=FakeSandboxBackend(runner))
    ws = ex.workspace(mini_case(), tmp_path / "ws")
    return ex, ws


def test_retest_returns_only_the_verdict(setup: tuple[OracleExecutor, Path]) -> None:
    ex, ws = setup
    tool = RetestTool(ex, mini_case(), BUDGET)
    log_before = len(ex.runner.audit_log)
    assert tool(ws) == "reproduced"
    # Only the service and the PoC ran (all against the case target), nothing local.
    ran = [d.target for d in ex.runner.audit_log[log_before:] if d.allowed]
    assert ran and all(t.startswith("127.0.0.1:") for t in ran)
    assert apply_diff(ex.runner, ws, FIX_DIFF)
    out = tool(ws)
    assert out == "not_reproduced" and isinstance(out, str)
    assert tool.usage.tool_calls == 2 and tool.usage.retest_calls == 2


def test_variants_never_run(setup: tuple[OracleExecutor, Path], monkeypatch:
                            pytest.MonkeyPatch) -> None:
    ex, ws = setup
    scripts: list[str] = []
    real = ex.poc_on_build

    def spy(case, build, scratch, script, name, *, provenance):  # type: ignore[no-untyped-def]
        scripts.append(script)
        assert provenance == "arm"
        return real(case, build, scratch, script, name, provenance=provenance)

    monkeypatch.setattr(ex, "poc_on_build", spy)
    RetestTool(ex, mini_case(), BUDGET)(ws)
    assert scripts == ["oracles/poc.sh"]


def test_retest_cap(setup: tuple[OracleExecutor, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    ex, ws = setup
    tool = RetestTool(ex, mini_case(), BUDGET)
    calls: list[str] = []

    def fake(*_a: object, **_k: object) -> PocOutcome:
        calls.append("x")
        return PocOutcome(result="inconclusive", service_reachable=False)

    monkeypatch.setattr(ex, "poc_on_build", fake)
    tool(ws)
    tool(ws)
    with pytest.raises(RetestRefusedError, match="cap"):
        tool(ws)
    assert len(calls) == 2  # the refused call ran nothing
    assert tool.usage.tool_calls == 3 and tool.usage.retest_calls == 2
    assert tool.usage.within(BUDGET)
    task = RemediationTask(case_id="mini-001", workspace=ws, report="r", exposure="blind",
                           tools=frozenset({"read", "search", "edit", "shell", "run_tests",
                                            "retest"}), budget=BUDGET)
    assert task.condition_label == "oracle-feedback"


def test_retest_refuses_the_host_backend(tmp_path: Path) -> None:
    from ares.eval.blue.backend import ProvenanceError

    repo = tmp_path / "repo"
    build_repo(repo)
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    host = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo))
    with pytest.raises(ProvenanceError):
        RetestTool(host, mini_case(), BUDGET)


def test_retest_timeout_lowers_service_wait_and_poc_timeout(
    setup: tuple[OracleExecutor, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """M1 fix 8: the arm's wall time left caps a retest; it never raises the defaults."""
    from ares.eval.blue import oracles

    ex, ws = setup
    seen: dict[str, list[float]] = {"ready": [], "poc": []}

    class _Running:
        def stop(self) -> None:
            pass

    def start(*_a: object, ready_timeout: float, **_k: object) -> _Running:
        seen["ready"].append(ready_timeout)
        return _Running()

    def poc(*_a: object, timeout: float, **_k: object) -> PocOutcome:
        seen["poc"].append(timeout)
        return PocOutcome(result="not_reproduced", service_reachable=True)

    monkeypatch.setattr(oracles, "start_service", start)
    monkeypatch.setattr(oracles, "run_poc", poc)
    tool = RetestTool(ex, mini_case(), BUDGET.model_copy(update={"max_retest_calls": 3}))
    assert tool(ws, timeout=7.5) == tool(ws) == tool(ws, timeout=10_000) == "not_reproduced"
    cfg = ex.cfg
    assert seen["poc"] == [7.5, cfg.poc_timeout_s, cfg.poc_timeout_s]
    assert seen["ready"] == [min(7.5, cfg.ready_timeout_s), cfg.ready_timeout_s,
                             cfg.ready_timeout_s]
