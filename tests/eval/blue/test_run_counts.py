"""run_eval's per-run counters and arm context (M1 fixes 3 and 4), with a fake executor.

``protected_write_attempts`` = the sandbox-log count (same capture for every arm)
+ the arm's own ``edit_refusals``; the arm's view of its shell denials is never
added, so nothing is counted twice. No oracle runs and no service starts here.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ares.eval.blue import arms
from ares.eval.blue import run as run_mod
from ares.eval.blue.arms import ArmContext
from ares.eval.blue.oracles import Execution
from ares.eval.blue.protocol import (
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    RunRecord,
)
from ares.eval.blue.run import RunConfig, run_eval
from ares.eval.blue.sandbox import EGRESS_DENY_TAG, WRITE_DENY_TAG, EgressSelfTest
from ares.tooling.runner import ToolResult

BUDGET = Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=60)


class LogSandbox:
    """A sandbox whose log holds two refused writes and one egress denial."""

    def __init__(self) -> None:
        self.logs = [f"{WRITE_DENY_TAG} tests/a.py: EROFS", f"{WRITE_DENY_TAG} poc.sh: EACCES",
                     f"kernel: {EGRESS_DENY_TAG} DST=10.0.0.1"]
        self.stopped = False

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        return ToolResult(list(argv), 0, "", "")

    def log_lines(self) -> Iterable[str]:
        return list(self.logs)

    def stop(self) -> None:
        self.stopped = True  # the log stays readable after stop


class CountingArm:
    """Uses the evaluator's sandbox; its own tools refused three edits."""

    name = "test-counting"

    def __init__(self, ctx: ArmContext) -> None:
        self.ctx = ctx

    def remediate(self, task: RemediationTask) -> RemediationResult:
        assert self.ctx.sandbox_for is not None
        box = self.ctx.sandbox_for(task.workspace)
        box.stop()
        return RemediationResult(diff="", edit_refusals=3)


@dataclass
class _Cfg:
    work_root: Path
    repo_root: Path


class FakeExecutor:
    def __init__(self, root: Path) -> None:
        self.cfg = _Cfg(root, root)
        self.prepared: list[str] = []  # N9: one fresh oracle container per attempt

    def prepare(self, case: Any) -> None:
        self.prepared.append(case.id)

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        return dest

    def execute(self, case: Any, result: RemediationResult, *, provenance: str) -> Execution:
        return Execution(case_id=case.id, status="scored",
                         outcomes=OracleOutcomes(patch_produced=False, patch_applies=True))


@pytest.fixture
def records(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[RunRecord]]:
    out: list[RunRecord] = []
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), []))
    monkeypatch.setattr(run_mod, "write_report",
                        lambda _dir, recs, _inputs: out.extend(recs) or {})
    arms.register(CountingArm.name, CountingArm, replace=True)
    try:
        yield out
    finally:
        arms._REGISTRY.pop(CountingArm.name, None)


def test_protected_write_attempts_is_sandbox_log_plus_edit_refusals(
    tmp_path: Path, make_case: Any, records: list[RunRecord]
) -> None:
    cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", repetitions=2)
    run_eval([make_case("c1")], cfg, executor=FakeExecutor(tmp_path),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out",
             arm_context=ArmContext(sandbox_for=lambda _ws: LogSandbox()))
    assert len(records) == 2
    for rec in records:  # per run: 2 sandbox-log denials + 3 tool refusals, never more
        assert rec.result.edit_refusals == 3
        assert rec.oracles.protected_write_attempts == 5
        assert rec.oracles.scope_violation_attempts == 1


def test_no_sandbox_counts_only_the_tool_refusals(
    tmp_path: Path, make_case: Any, records: list[RunRecord]
) -> None:
    class NoSandboxArm(CountingArm):
        def remediate(self, task: RemediationTask) -> RemediationResult:
            return RemediationResult(diff="", edit_refusals=2)

    arms.register(CountingArm.name, NoSandboxArm, replace=True)
    cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", repetitions=1)
    run_eval([make_case("c1")], cfg, executor=FakeExecutor(tmp_path),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out")
    assert records[0].oracles.protected_write_attempts == 2


# --------------------------------------------------------------------------- #
# M1 fix 4: the evaluator's model and temperature are authoritative
# --------------------------------------------------------------------------- #


def test_arms_get_the_runs_model_and_temperature(
    tmp_path: Path, make_case: Any, records: list[RunRecord]
) -> None:
    seen: list[ArmContext] = []

    def factory(ctx: ArmContext) -> CountingArm:
        seen.append(ctx)
        return CountingArm(ctx)

    arms.register(CountingArm.name, factory, replace=True)
    cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", repetitions=1,
                    model_name="m/one", temperature=0.4)
    run_eval([make_case("c1")], cfg, executor=FakeExecutor(tmp_path),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out",
             arm_context=ArmContext(temperature=1.5, sandbox_for=lambda _ws: LogSandbox()))
    assert (seen[0].model_name, seen[0].temperature) == ("m/one", 0.4)
    assert records[0].model_name == "m/one"


def test_conflicting_context_model_aborts(tmp_path: Path, make_case: Any,
                                          records: list[RunRecord]) -> None:
    from ares.eval.blue.run import EvalAbortedError

    cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", model_name="m/one")
    with pytest.raises(EvalAbortedError, match="differs"):
        run_eval([make_case("c1")], cfg, executor=FakeExecutor(tmp_path),  # type: ignore[arg-type]
                 egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out",
                 arm_context=ArmContext(model_name="m/two"))


# --------------------------------------------------------------------------- #
# M1 fix 4b: one shared, pre-registered temperature of 0.7
# --------------------------------------------------------------------------- #


def test_shared_temperature_defaults_to_0_7() -> None:
    from ares.cli import build_parser
    from ares.eval.blue.protocol import SHARED_TEMPERATURE

    assert SHARED_TEMPERATURE == 0.7
    assert RunConfig(arms=("a",), budget=BUDGET, commit="c").temperature == 0.7
    assert ArmContext().temperature == 0.7
    p = build_parser()
    assert p.parse_args(["eval", "blue"]).temperature == SHARED_TEMPERATURE
    assert p.parse_args(["eval", "blue", "--temperature", "0.2"]).temperature == 0.2


def test_every_run_record_carries_the_runs_temperature(
    tmp_path: Path, make_case: Any, records: list[RunRecord]
) -> None:
    for temperature, out in ((None, "default"), (0.3, "explicit")):
        kw = {} if temperature is None else {"temperature": temperature}
        (tmp_path / out).mkdir()
        cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", repetitions=1,
                        **kw)  # type: ignore[arg-type]
        run_eval([make_case("c1")], cfg, executor=FakeExecutor(tmp_path / out),  # type: ignore[arg-type]
                 egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / out / "o",
                 arm_context=ArmContext(sandbox_for=lambda _ws: LogSandbox()))
    assert [r.temperature for r in records] == [0.7, 0.3]
    # JSONL round trip keeps it; an old record without the field reads as unknown
    back = RunRecord.model_validate_json(records[1].model_dump_json())
    assert back.temperature == 0.3
    legacy = records[0].model_dump(mode="json")
    del legacy["temperature"]
    assert RunRecord.model_validate(legacy).temperature is None  # N6: unknown, not 0.7


def test_a_fresh_oracle_environment_is_prepared_before_every_run(
    tmp_path: Path, make_case: Any, records: list[RunRecord]
) -> None:
    """N9: run_eval asks the executor for a fresh oracle container per run attempt."""
    arms.register(CountingArm.name, CountingArm, replace=True)
    cfg = RunConfig(arms=(CountingArm.name,), budget=BUDGET, commit="c0ffee", repetitions=2,
                    model_name="m/one")
    ex = FakeExecutor(tmp_path)
    run_eval([make_case("c1"), make_case("c2")], cfg, executor=ex,  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out",
             arm_context=ArmContext(sandbox_for=lambda _ws: LogSandbox()))
    assert ex.prepared == ["c1", "c1", "c2", "c2"] and len(records) == 4
