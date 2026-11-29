"""The v2 study's run order and the task-equality test (task 6.4, design §2.5, §10.4).

The rotation is checked as a pure function, then through the real ``run_eval`` loop with
recording arms: the order that is pre-registered is the order that runs. Fakes only.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue" / "arms"))

from test_run_wiring import OK, FakeExecutor  # noqa: E402

from ares.eval.blue import arms  # noqa: E402
from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue.arms import ArmContext  # noqa: E402
from ares.eval.blue.cases import REPO_ROOT  # noqa: E402
from ares.eval.blue.protocol import (  # noqa: E402
    Budget,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
)
from ares.eval.blue.run import EvalAbortedError, RunConfig, run_eval  # noqa: E402
from ares.eval.blue.v2_order import flat_runs, rotated, run_order  # noqa: E402

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "v2_preflight.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v2_preflight_order_under_test", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_preflight_order_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


pre = _load()
STUDY_ARMS = ["baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2",
              "ares-blue-v2-sweep"]
STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)


# --- the rotation as a pure function ---------------------------------------------------


def test_cell_zero_keeps_the_listed_order_and_each_cell_rotates_by_one() -> None:
    assert rotated(STUDY_ARMS, 0) == STUDY_ARMS
    assert rotated(STUDY_ARMS, 1) == [*STUDY_ARMS[1:], STUDY_ARMS[0]]
    assert rotated(STUDY_ARMS, 5) == STUDY_ARMS and rotated(STUDY_ARMS, 7) == rotated(STUDY_ARMS, 2)
    assert rotated([], 3) == []
    with pytest.raises(ValueError, match="negative"):
        rotated(STUDY_ARMS, -1)


def test_every_cell_holds_all_five_arms_consecutively_and_the_first_arm_follows_the_rotation(
) -> None:
    """Spec "Arms are interleaved with a rotating order": two cases, three repetitions."""
    cells = run_order(["case-a", "case-b"], STUDY_ARMS, repetitions=3)
    assert len(cells) == 6
    assert [c.index for c in cells] == list(range(6))
    for c in cells:
        assert sorted(c.arms) == sorted(STUDY_ARMS) and len(c.arms) == 5
    assert [c.arms[0] for c in cells] == [STUDY_ARMS[i % 5] for i in range(6)]
    # case-major, then repetition; the exposure is the study's only one
    assert [(c.case_id, c.repetition) for c in cells] == [
        ("case-a", 0), ("case-a", 1), ("case-a", 2), ("case-b", 0), ("case-b", 1),
        ("case-b", 2)]
    runs = flat_runs(cells)
    assert len(runs) == 30 and runs[0] == ("case-a", "blind", 0, "baseline-harness")
    # five consecutive runs share a cell
    for i in range(0, 30, 5):
        assert len({r[:3] for r in runs[i:i + 5]}) == 1


def test_no_arm_always_runs_first_or_last_over_a_full_rotation() -> None:
    cells = run_order([f"c{i}" for i in range(5)], STUDY_ARMS, repetitions=1)
    assert sorted(c.arms[0] for c in cells) == sorted(STUDY_ARMS)
    assert sorted(c.arms[-1] for c in cells) == sorted(STUDY_ARMS)


def test_the_generator_refuses_bad_input() -> None:
    with pytest.raises(ValueError, match="repetitions"):
        run_order(["c"], STUDY_ARMS, repetitions=0)
    with pytest.raises(ValueError, match="twice"):
        run_order(["c"], ["a", "a"], repetitions=1)
    with pytest.raises(ValueError, match="exposure"):
        run_order(["c"], STUDY_ARMS, repetitions=1, exposures=())


# --- the evaluator loop executes the generated order -----------------------------------

REC = [f"rec-{n}" for n in STUDY_ARMS]  # recording stand-ins; the real arms stay registered


class RecordingArm:
    """Records the task signature (workspace CONTENT, not path) and succeeds with no diff."""

    def __init__(self, name: str, ctx: ArmContext, rig: Rig) -> None:
        self.name, self.rig = name, rig
        rig.ctxs[name] = ctx

    def remediate(self, task: RemediationTask) -> RemediationResult:
        if self.rig.boom_at is not None and len(self.rig.log) == self.rig.boom_at:
            raise EvalAbortedError("the run was stopped between two arms")
        self.rig.log.append((self.name, task.case_id, pre.task_signature(task)))
        return RemediationResult(diff="", usage=Usage(tool_calls=1))


class Rig:
    def __init__(self) -> None:
        self.log: list[tuple[str, str, dict[str, Any]]] = []
        self.ctxs: dict[str, ArmContext] = {}
        self.records: list[RunRecord] = []
        self.boom_at: int | None = None

    def launch(self, tmp: Path, cases: list[Any], **kw: Any) -> None:
        base: dict[str, Any] = {"arms": tuple(REC), "budget": STUDY, "commit": "c0ffee",
                                "repetitions": 3}
        run_eval(cases, RunConfig(**{**base, **kw}),
                 executor=FakeExecutor(tmp),  # type: ignore[arg-type]
                 egress_check=lambda: OK, out_dir=tmp / "out")


@pytest.fixture
def rig(monkeypatch: pytest.MonkeyPatch) -> Iterator[Rig]:
    r = Rig()
    for name in REC:
        arms.register(name, lambda ctx, n=name: RecordingArm(n, ctx, r), replace=True)
    real = run_mod.write_report
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), {}))
    monkeypatch.setattr(run_mod, "write_report", lambda d, recs, inp: (
        r.records.extend(recs), real(d, recs, inp))[1])
    yield r
    for name in REC:
        arms._REGISTRY.pop(name, None)


def test_the_loop_runs_the_pre_registered_rotation(
        tmp_path: Path, make_case: Any, rig: Rig) -> None:
    rig.launch(tmp_path, [make_case("case-a"), make_case("case-b")], rotate_arms=True)
    want = flat_runs(run_order(["case-a", "case-b"], REC, repetitions=3))
    assert [(r.case_id, r.exposure, r.repetition, r.arm) for r in rig.records] == want
    assert [name for name, _cid, _sig in rig.log] == [w[3] for w in want]
    # and it is a real rotation: the first arm of each cell is not always the same
    assert len({w[3] for w in want[::5]}) == 5


def test_without_the_flag_every_cell_keeps_the_listed_order(
        tmp_path: Path, make_case: Any, rig: Rig) -> None:
    rig.launch(tmp_path, [make_case("case-a")])  # rotate_arms defaults to False
    assert [n for n, _c, _s in rig.log] == REC * 3
    assert RunConfig.__dataclass_fields__["rotate_arms"].default is False


def test_a_stop_between_two_cells_leaves_every_arm_with_the_same_cells(
        tmp_path: Path, make_case: Any, rig: Rig) -> None:
    """Spec "A spend stop leaves equal cells", under the rotation: the stop lands mid-cell, and
    only complete cells are kept for every arm."""
    rig.boom_at = 12  # the 13th run: the third arm of the third cell
    with pytest.raises(EvalAbortedError):
        rig.launch(tmp_path, [make_case("case-a"), make_case("case-b")], rotate_arms=True)
    assert len(rig.log) == 12  # two complete cells, then the third began and stopped
    per_arm = {n: sum(1 for r in rig.records if r.arm == n) for n in REC}
    assert len(rig.records) == 10 and set(per_arm.values()) == {2}


# --- one task and one context per cell, the same for every arm --------------------------


def test_the_serialised_task_and_context_are_equal_for_all_five_arms(
        tmp_path: Path, make_case: Any, rig: Rig) -> None:
    """Spec "Task equality across arms": for each (case, repetition) the five arms receive the
    same report, workspace content, protected paths, exposure, tools, output format and the
    study budget; one context (model, temperature) is handed to all of them."""
    model = "deepseek/deepseek-chat"
    rig.launch(tmp_path, [make_case("case-a"), make_case("case-b")], repetitions=2,
               rotate_arms=True, model_name=model)
    assert len(rig.log) == 20
    for i in range(0, 20, 5):  # each cell: five consecutive runs of the five arms
        cell = rig.log[i:i + 5]
        assert sorted(n for n, _c, _s in cell) == sorted(REC)
        assert pre.check_task_equality({n: sig for n, _c, sig in cell}) == []
        for _n, _c, sig in cell:
            assert sig["budget"] == STUDY.model_dump()  # the study budget, for every arm
            assert sig["workspace_sha256"] and sig["exposure"] == "blind"
            assert "workspace" not in sig and "retest" not in sig["tools"]
    assert len({id(c) for c in rig.ctxs.values()}) == 1  # one context object for all five
    ctx = next(iter(rig.ctxs.values()))
    assert (ctx.model_name, ctx.temperature) == (model, 0.7)
    assert pre.context_signature(ctx) == {"model_name": model, "temperature": 0.7,
                                          "settings": sorted(ctx.settings), "sandbox": False}


def test_a_differing_task_names_the_arm_and_the_field() -> None:
    base = {"report": "r", "budget": {"max_tokens": 1}, "tools": ["read"], "workspace_sha256": "a"}
    sigs = {"arm-1": base, "arm-2": base, "arm-3": {**base, "budget": {"max_tokens": 2}},
            "arm-4": {**base, "report": "other report"}}
    problems = pre.check_task_equality(sigs)
    assert "arm-3: budget differs from arm-1's" in problems
    assert "arm-4: report differs from arm-1's" in problems
    assert len(problems) == 2
    assert pre.check_task_equality({"only": base}) == []


def test_the_task_signature_ignores_the_workspace_path_but_not_its_content(
        tmp_path: Path) -> None:
    def task(ws: Path) -> RemediationTask:
        return RemediationTask(case_id="c", workspace=ws, report="r", exposure="blind",
                               budget=STUDY)

    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for d, body in ((a, "x = 1\n"), (b, "x = 1\n"), (c, "x = 2\n")):
        d.mkdir()
        (d / "app.py").write_text(body)
    assert pre.task_signature(task(a)) == pre.task_signature(task(b))
    assert pre.task_signature(task(a)) != pre.task_signature(task(c))
    assert pre.task_signature(task(tmp_path / "missing"))["workspace_sha256"] is None
