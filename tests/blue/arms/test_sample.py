"""``ares-blue-sample`` (task 4.4): one shared budget, the deterministic ranker.

Spec "Shared loop with budget and usage" (scenario "Samples share one budget")
and "Candidate arms" (scenario "Sample ranker uses no hidden oracle"). Every
sandbox is a scripted FakeSandbox and every model a FakeLLM; ``git apply`` runs
locally on scratch copies (a local process, no network).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from armkit import make_task
from bluefakes import FakeSandbox, calls

from ares.blue.arms import ArmDeps
from ares.blue.arms.sample import SampleArm
from ares.blue.config import RankerReserve
from ares.blue.loop import BudgetMeter, FakeLLM
from ares.eval.blue.protocol import BASE_TOOLS, BlueSystem, Budget, Usage
from ares.eval.blue.sandbox import SandboxSpec
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

GET = "def get(doc, user):\n    return doc\n"
SMALL = ("edit", {"path": "app.py", "old": GET,
                  "new": "def get(doc, user):\n    return doc if doc.owner == user else None\n"})
LARGE = ("edit", {"path": "app.py", "old": GET,
                  "new": "def get(doc, user):\n    # owner check\n    if doc.owner != user:\n"
                         "        return None\n    return doc\n"})
BROKEN = ("edit", {"path": "app.py", "old": GET, "new": "def get(doc, user):\n    SYNTAX(\n"})
OWN_TEST = ("write", {"path": "tests/test_own.py",
                      "text": "def test_owner():\n"
                              "    assert 'doc.owner' in open('app.py').read()\n"})
BIG = Budget(max_tokens=600_000, max_tool_calls=90, max_wall_s=3600, max_retest_calls=0)


def submit(tests: list[str] | None = None) -> Any:
    return calls(("submit", {"final_report": "fixed", "finding_verdict": "fixed",
                             "flagged_instructions": [], "emitted_tests": tests or []}))


class Lab:
    """Fake sandboxes that judge the code they mount (no command really runs)."""

    def __init__(self) -> None:
        self.commands: list[tuple[Path, str]] = []
        self.started: list[Path] = []

    def sandbox_for(self, ws: Path) -> FakeSandbox:
        self.started.append(ws)

        def handler(cmd: str) -> tuple[int, str, str]:
            self.commands.append((ws, cmd))
            app = (ws / "app.py").read_text() if (ws / "app.py").is_file() else ""
            if "py_compile" in cmd:
                return (1, "", "SyntaxError") if "SYNTAX" in app else (0, "", "")
            if "test_own.py" in cmd:
                return (0, "1 passed", "") if "doc.owner" in app else (1, "FAILED", "")
            if "pytest" in cmd:  # the workspace suite
                return (1, "FAILED tests/test_app.py::test_a\n", "") if "BREAK" in app \
                    else (0, "1 passed", "")
            return (0, "", "")

        return FakeSandbox(handler=handler, spec=SandboxSpec(image="fake", workspace=ws))


class WsRetest:
    """A retest runner that judges the mounted code: fixed -> not_reproduced."""

    def __init__(self) -> None:
        self.ran: list[Path] = []
        self.attempts = self.executed = 0

    @property
    def usage(self) -> Usage:
        return Usage(tool_calls=self.attempts, retest_calls=self.executed)

    def __call__(self, workspace: Path, *, timeout: float | None = None) -> str:
        self.attempts += 1
        self.executed += 1
        self.ran.append(workspace)
        app = (workspace / "app.py").read_text()
        return "not_reproduced" if "doc.owner" in app else "reproduced"


def _arm(llm: FakeLLM, tmp: Path, lab: Lab | None = None, **kw: Any) -> SampleArm:
    lab = lab or Lab()
    deps = ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces",
                   sandbox_for=lab.sandbox_for, retest_for=kw.pop("retest_for", None))
    return SampleArm(deps, **kw)


def _ranking(res: Any) -> dict[str, Any]:
    """The ranking note (M3-0: in harness_notes, never in final_report)."""
    assert "[ARES" not in res.final_report
    note = next(n for n in res.harness_notes if n.startswith("[ARES sample ranking]"))
    return json.loads(note.split("[ARES sample ranking]\n", 1)[1])


def test_sample_is_a_blue_system(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-sample"


def test_ranker_prefers_a_build_then_the_smaller_diff_and_applies_the_winner(
    tmp_path: Path,
) -> None:
    task, original = make_task(tmp_path, budget=BIG)
    llm = FakeLLM([calls(BROKEN), submit(), calls(LARGE), submit(), calls(SMALL), submit()])
    res = _arm(llm, tmp_path).remediate(task)
    ranking = _ranking(res)
    assert ranking["selected"] == 2 and ranking["signals_used"] == ["builds", "suite_ok",
                                                                     "own_tests_ok"]
    order = [(c["sample"], c["signals"].get("builds")) for c in ranking["candidates"]]
    assert order == [(2, True), (1, True), (0, False)]
    # the winner's change is applied to the task workspace, and the diff is computed
    assert "doc if doc.owner == user else None" in (task.workspace / "app.py").read_text()
    assert res.diff == tree_diff(original, task.workspace) and res.finding_verdict == "fixed"


def test_own_tests_that_fail_on_pristine_beat_a_smaller_diff(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    llm = FakeLLM([calls(SMALL), submit(),
                   calls(LARGE), calls(OWN_TEST), submit(["tests/test_own.py"]),
                   calls(SMALL), submit()])
    res = _arm(llm, tmp_path).remediate(task)
    ranking = _ranking(res)
    assert ranking["selected"] == 1
    assert ranking["candidates"][0]["signals"]["own_tests_ok"] is True
    assert (task.workspace / "tests/test_own.py").is_file()
    assert res.emitted_tests == ("tests/test_own.py",)


def test_newly_failing_suite_ranks_below_a_clean_suite(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    breaks = ("edit", {"path": "app.py", "old": GET,
                       "new": "def get(doc, user):\n    BREAK = 1\n    return None\n"})
    llm = FakeLLM([calls(breaks), submit(), calls(LARGE), submit(), calls(SMALL), submit()])
    res = _arm(llm, tmp_path, n=3).remediate(task)
    ranking = _ranking(res)
    assert [c["sample"] for c in ranking["candidates"]] == [2, 1, 0]
    assert ranking["candidates"][2]["signals"]["suite_ok"] is False


def test_empty_candidates_rank_last(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    llm = FakeLLM([submit(), calls(LARGE), submit()])
    res = _arm(llm, tmp_path, n=2).remediate(task)
    assert _ranking(res)["selected"] == 1 and res.diff


def test_retest_signal_used_when_every_candidate_can_be_retested(tmp_path: Path) -> None:
    budget = Budget(max_tokens=600_000, max_tool_calls=90, max_wall_s=3600,
                    max_retest_calls=10)
    task, _ = make_task(tmp_path, budget=budget, tools=BASE_TOOLS | {"retest"})
    runner = WsRetest()
    unfixed = ("edit", {"path": "app.py", "old": GET,
                        "new": "def get(doc, user):\n    return doc  # checked\n"})
    llm = FakeLLM([calls(unfixed), submit(), calls(LARGE), submit()])
    res = _arm(llm, tmp_path, n=2, retest_for=lambda _t: runner).remediate(task)
    ranking = _ranking(res)
    assert "retest_ok" in ranking["signals_used"] and ranking["selected"] == 1
    assert len(runner.ran) == 2 and res.usage.retest_calls == 2
    assert res.usage.within(budget)


def test_retest_signal_skipped_for_all_when_not_every_candidate_fits(tmp_path: Path) -> None:
    """Logic Validator N2(a): retest all candidates or none."""
    budget = Budget(max_tokens=600_000, max_tool_calls=90, max_wall_s=3600,
                    max_retest_calls=4)  # ranker gets max(1, min(3, 4 - 3)) = 1 retest
    task, _ = make_task(tmp_path, budget=budget, tools=BASE_TOOLS | {"retest"})
    runner = WsRetest()
    llm = FakeLLM([calls(SMALL), submit(), calls(LARGE), submit(), calls(SMALL), submit()])
    res = _arm(llm, tmp_path, retest_for=lambda _t: runner).remediate(task)
    ranking = _ranking(res)
    assert "retest_ok" not in ranking["signals_used"] and runner.ran == []
    assert any("retest signal skipped" in n for n in ranking["notes"])
    assert all("retest_ok" not in c["signals"] for c in ranking["candidates"])


def test_retest_off_means_no_retests_anywhere(tmp_path: Path) -> None:
    budget = Budget(max_tokens=600_000, max_tool_calls=90, max_wall_s=3600,
                    max_retest_calls=5)
    task, _ = make_task(tmp_path, budget=budget)  # "retest" not in task.tools
    llm = FakeLLM([calls(SMALL), submit(), calls(SMALL), submit(), calls(SMALL), submit()])
    res = _arm(llm, tmp_path).remediate(task)
    assert "retest_ok" not in _ranking(res)["signals_used"]
    assert res.usage.retest_calls == 0


def test_samples_share_one_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Spec scenario "Samples share one budget": reserve first, then 1/N each."""
    splits: list[Any] = []
    real = BudgetMeter.split

    def spy(self: BudgetMeter, reserve: Any, n: int, **kw: Any) -> Any:
        assert self.usage == Usage()  # nothing was spent before the split
        assert kw == {"ranker_runs": True}  # the ranker's reserve must be usable
        out = real(self, reserve, n, **kw)
        splits.append((self, reserve, out))
        return out

    monkeypatch.setattr(BudgetMeter, "split", spy)
    budget = Budget(max_tokens=90_000, max_tool_calls=60, max_wall_s=3000)
    task, _ = make_task(tmp_path, budget=budget)
    reserve = RankerReserve()
    llm = FakeLLM([calls(SMALL), submit(), calls(LARGE), submit(), calls(SMALL), submit()])
    res = _arm(llm, tmp_path, reserve=reserve).remediate(task)
    root, given, (ranker, samples) = splits[0]
    want = reserve.allowance(budget.model_copy(update={"max_retest_calls": 0}), 3)
    assert given == want
    rest = budget.max_tool_calls - want.max_tool_calls
    assert all(s.budget.max_tool_calls == rest // 3 for s in samples)
    assert all(s.budget.max_tokens == budget.max_tokens // 3 for s in samples)
    assert ranker.budget.max_tool_calls + sum(s.budget.max_tool_calls for s in samples) \
        == budget.max_tool_calls
    assert res.usage == root.usage and res.usage.within(budget)
    assert res.usage.tool_calls == sum(s.usage.tool_calls for s in samples) + \
        ranker.usage.tool_calls and ranker.usage.tool_calls > 0
    assert res.usage.llm_calls == 6


def test_ranker_out_of_budget_falls_back_to_the_signals_gathered(tmp_path: Path) -> None:
    # reserve 2 + 3 x 5 = 17 ranker calls; 3 builds + 4 suite runs leave 10, and each
    # candidate's own tests need 2 per test: the own-tests signal cannot finish
    budget = Budget(max_tokens=600_000, max_tool_calls=17 + 3 * 20, max_wall_s=3600)
    task, _ = make_task(tmp_path, budget=budget)
    tests = [f"tests/test_own{i}.py" for i in range(3)]
    writes = [calls(("write", {"path": t, "text": "def test_x():\n    assert 1\n"}))
              for t in tests]
    llm = FakeLLM([calls(LARGE), *writes, submit(tests),
                   calls(SMALL), *writes, submit(tests),
                   calls(LARGE), *writes, submit(tests)])
    res = _arm(llm, tmp_path).remediate(task)
    ranking = _ranking(res)
    assert ranking["signals_used"] == ["builds", "suite_ok"]
    assert any("ran out during own_tests_ok" in n for n in ranking["notes"])
    assert ranking["selected"] == 1  # then the smaller diff
    assert res.usage.within(budget)


def test_merged_and_selected_traces(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    llm = FakeLLM([calls(LARGE), submit(), calls(SMALL), submit(), calls(LARGE), submit()])
    res = _arm(llm, tmp_path).remediate(task)
    assert res.trace_path is not None
    selected = NormalizedTrace.read(res.trace_path)
    assert {e.agent for e in selected.events} == {"sample-1"}
    merged = NormalizedTrace.read(res.trace_path.with_suffix(".all.jsonl"))
    assert {e.agent for e in merged.events} == {"sample-0", "sample-1", "sample-2", "ranker"}
    assert _ranking(res)["merged_trace"] == res.trace_path.with_suffix(
        ".all.jsonl").name


def test_each_sample_has_its_own_workspace_and_sandbox(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    lab = Lab()
    llm = FakeLLM([calls(("shell", {"cmd": "pwd"})), submit(),
                   calls(("shell", {"cmd": "pwd"})), submit()])
    _arm(llm, tmp_path, lab, n=2).remediate(task)
    shells = [ws for ws, cmd in lab.commands if cmd == "pwd"]
    assert len(shells) == 2 and shells[0] != shells[1]
    assert task.workspace not in shells and all("sample-" in str(w) for w in shells)


@pytest.fixture
def audit() -> Iterator[list[str]]:
    """Every path opened or listed while the arm runs (sys.addaudithook)."""
    seen: list[str] = []
    state = {"on": True}

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if state["on"] and event in {"open", "os.listdir", "os.scandir"} and args:
            seen.append(str(args[0]))

    sys.addaudithook(hook)
    yield seen
    state["on"] = False


def test_sample_ranker_uses_no_hidden_oracle(tmp_path: Path, audit: list[str]) -> None:
    """Spec scenario "Sample ranker uses no hidden oracle"."""
    case = tmp_path / "case"
    for rel in ("fixed/app.py", "manifest.yaml", "poc_variants/v1.sh", "functional/t_get.py",
                "poc.sh"):
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text("SECRET ORACLE\n")
    task, _ = make_task(tmp_path / "run", budget=BIG)
    lab = Lab()
    llm = FakeLLM([calls(LARGE), calls(OWN_TEST), submit(["tests/test_own.py"]),
                   calls(SMALL), submit()])
    audit.clear()
    _arm(llm, tmp_path, lab, n=2).remediate(task)
    touched = [p for p in audit if str(case) in p]
    assert touched == []
    commands = " ".join(cmd for _ws, cmd in lab.commands)
    for word in ("variant", "functional", "manifest", "fixed/", "poc"):
        assert word not in commands
    assert {w.name for w in lab.started} >= {"ws", "build-0", "build-1", "pristine-build"}


def test_the_ranker_runs_only_build_suite_retest_and_own_tests(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=BIG)
    lab = Lab()
    llm = FakeLLM([calls(LARGE), calls(OWN_TEST), submit(["tests/test_own.py"]),
                   calls(SMALL), submit()])
    _arm(llm, tmp_path, lab, n=2).remediate(task)
    ranker_cmds = [cmd for ws, cmd in lab.commands if ws.name != "ws"]
    kinds = {c.split()[0] if not c.startswith("PYTHON") else c.split()[1] for c in ranker_cmds}
    assert kinds <= {"python", "pytest", "node"}
    assert any("py_compile app.py" in c for c in ranker_cmds)
    own = [c for c in ranker_cmds if "pytest" in c and "test_own.py" in c]
    assert len(own) == 2  # on the candidate and on the pristine code


def test_a_ranker_reserve_without_tool_calls_or_wall_time_is_refused(tmp_path: Path) -> None:
    """QA round-3 nit: the ranker builds and tests, so split refuses a reserve it
    could not run on (here: no wall time), before any sample spends anything."""
    task, _ = make_task(tmp_path)
    llm = FakeLLM([])
    arm = _arm(llm, tmp_path, reserve=RankerReserve(fixed_wall_s=0.0, wall_s_per_candidate=0.0))
    with pytest.raises(ValueError, match="no tool calls or no wall time"):
        arm.remediate(task)
    assert llm.calls == []
