"""The ``ares eval blue`` run loop and CLI (task 6.2)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from miniapp import FIX_DIFF, FakeSandboxBackend, build_repo, free_port, mini_case, service_factory

from ares.cli import main
from ares.eval.blue import arms
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import Budget, RemediationResult, RemediationTask, Usage
from ares.eval.blue.run import RunConfig, run_eval
from ares.eval.blue.sandbox import EgressSelfTest, SandboxEgressError
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

BUDGET = Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=60)


class FixerArm:
    name = "test-fixer"

    def __init__(self) -> None:
        self.tasks: list[RemediationTask] = []

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.tasks.append(task)
        return RemediationResult(diff=FIX_DIFF, finding_verdict="fixed",
                                 usage=Usage(tokens_in=10, tool_calls=1))


@pytest.fixture
def fixer() -> Iterator[FixerArm]:
    arm = FixerArm()
    arms.register(arm.name, lambda _ctx: arm, replace=True)
    yield arm
    arms._REGISTRY.pop(arm.name, None)


def _executor(tmp_path: Path) -> OracleExecutor:
    build_repo(tmp_path / "repo")
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    return OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=tmp_path / "repo",
                                                 health_interval_s=0.2, poc_timeout_s=20,
                                                 test_timeout_s=20),
                          service_for=service_factory(free_port()),
                          backend=FakeSandboxBackend(runner))


@pytest.mark.skipif(shutil.which("curl") is None, reason="curl not available")
def test_run_eval_end_to_end(tmp_path: Path, fixer: FixerArm) -> None:
    ex = _executor(tmp_path)
    cfg = RunConfig(arms=(fixer.name,), budget=BUDGET, commit="abc", repetitions=1)
    paths = run_eval([mini_case()], cfg, executor=ex, out_dir=tmp_path / "out",
                     egress_check=lambda: EgressSelfTest(True, "fake"))
    summary = json.loads(paths["summary_json"].read_text())
    (cond,) = summary["conditions"]
    assert cond["headline"]["full"]["strict_fix"]["k"] == 1
    (task,) = fixer.tasks
    assert task.report == "b" and task.exposure == "blind"
    assert [p.path for p in task.protected_paths] == ["tests/run.sh"]
    assert not task.workspace.exists()  # workspaces are cleaned up after each run


def test_egress_failure_aborts_before_any_run(tmp_path: Path, fixer: FixerArm) -> None:
    def failing() -> EgressSelfTest:
        raise SandboxEgressError("connection to 192.0.2.1 succeeded")

    cfg = RunConfig(arms=(fixer.name,), budget=BUDGET, commit="abc", repetitions=1)
    with pytest.raises(SandboxEgressError):
        run_eval([mini_case()], cfg, executor=_executor(tmp_path), out_dir=tmp_path / "out",
                 egress_check=failing)
    assert fixer.tasks == [] and not (tmp_path / "out").exists()


def test_cli_run_aborts_without_sandbox(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    assert main(["eval", "blue", "--manifest", str(tmp_path / "none.yaml")]) == 2
    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest",
                        lambda _p: type("M", (), {"cases": (mini_case(),)})())
    monkeypatch.setattr("ares.eval.blue.sandbox.available_runtime", lambda: None)
    assert main(["eval", "blue", "--split", "dev", "--manifest", str(manifest), "--out",
                 str(tmp_path / "o")]) == 3
    assert "no container runtime" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


def test_cli_recompute(tmp_path: Path, make_record, capsys) -> None:  # type: ignore[no-untyped-def]
    from ares.eval.blue.report import write_report

    first = write_report(tmp_path / "run", [make_record("r1"), make_record("r2")])
    assert main(["eval", "blue", "--recompute", str(first["runs"]), "--manifest",
                 str(tmp_path / "absent.yaml"), "--out", str(tmp_path / "re")]) == 0
    assert (tmp_path / "re" / "summary.json").read_text() == first["summary_json"].read_text()


def test_cli_recompute_refuses_an_unshared_temperature(  # type: ignore[no-untyped-def]
    tmp_path: Path, make_record, capsys,
) -> None:
    from ares.eval.blue.report import write_report

    first = write_report(tmp_path / "run", [make_record("r1", split="test", temperature=0.3)])
    assert main(["eval", "blue", "--recompute", str(first["runs"]), "--manifest",
                 str(tmp_path / "absent.yaml"), "--out", str(tmp_path / "re")]) == 2
    assert "refused" in capsys.readouterr().err and not (tmp_path / "re").exists()


def test_cli_commit_defaults_to_head() -> None:
    import subprocess

    from ares.cli import _head_commit

    head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,  # noqa: S607
                          text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607
                           capture_output=True, text=True, check=True).stdout.strip()
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    # A tree with uncommitted tracked changes is recorded as <sha>+dirty (Validator LOW).
    assert _head_commit(runner) == (head + "+dirty" if dirty else head)


def test_cli_cases_filter_selects_and_refuses_unknown_ids() -> None:
    from ares.cli import _select_cases, build_parser
    from ares.eval.blue.cases import load_manifest

    cases = tuple(c for c in load_manifest().cases if c.split == "dev")
    assert [c.id for c in _select_cases(cases, "owasp-001")] == ["owasp-001"]
    assert _select_cases(cases, None) == cases
    with pytest.raises(ValueError, match="owasp-002"):
        _select_cases(cases, "owasp-001,owasp-002")  # a test case is not in --split dev
    args = build_parser().parse_args(["eval", "blue", "--cases", "owasp-001,owasp-003"])
    assert args.cases == "owasp-001,owasp-003"


def test_cli_model_defaults_to_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.cli import _model_name

    monkeypatch.setenv("ARES_MODEL_NAME", "deepseek/deepseek-chat")
    assert _model_name("") == "deepseek/deepseek-chat" and _model_name("x/y") == "x/y"
    monkeypatch.delenv("ARES_MODEL_NAME")
    assert _model_name("") == ""
