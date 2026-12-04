"""The optional ``retest`` Blue tool (task 2.5), with a fake RetestTool.

Spec "Retest returns only a verdict", scenario "No payload in the tool result".
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeRetest, RecordingTracer, calls, make_ctx, run_tool

from ares.blue.loop import Allowance, BlueLoop, FakeLLM
from ares.blue.tools import toolkit
from ares.blue.tools.base import ToolContext
from ares.blue.tools.retest import REFUSED, retest_tool
from ares.eval.blue.protocol import BASE_TOOLS, Budget, Usage

WITH_RETEST = BASE_TOOLS | {"retest"}


def _ctx(tmp_path: Path, **kw: Any) -> ToolContext:
    kw.setdefault("tools", WITH_RETEST)
    return make_ctx(tmp_path, {"app.py": "x = 1\n"}, **kw)


def _run(ctx: ToolContext, runner: FakeRetest, n: int) -> list[str]:
    """``n`` retest calls through the loop; returns the tool results."""
    loop = BlueLoop(FakeLLM([calls("retest")] * n + [calls(("submit", {
        "final_report": "r", "finding_verdict": "fixed"}))]),
        toolkit(ctx, runner), ctx.meter, ctx.tracer)
    out = loop.run("sys", [], ["retest"])
    assert out.stopped_by == "submit"
    return [m["content"] for m in out.messages if m["role"] == "tool"][:-1]


# --------------------------------------------------------------------------- #
# Offered only when enabled
# --------------------------------------------------------------------------- #


def test_retest_is_offered_only_when_the_task_enables_it(tmp_path: Path) -> None:
    assert "retest" not in toolkit(_ctx(tmp_path / "a", tools=BASE_TOOLS), FakeRetest())
    assert "retest" in toolkit(_ctx(tmp_path / "b"), FakeRetest())
    with pytest.raises(ValueError, match="no RetestTool"):
        toolkit(_ctx(tmp_path / "c"))


# --------------------------------------------------------------------------- #
# Spec scenario "No payload in the tool result"
# --------------------------------------------------------------------------- #


def _assert_no_payload(texts: list[str], tracer: RecordingTracer) -> None:
    blob = json.dumps(texts) + repr(tracer.spans)
    for size in (8, 12):  # no substring of the reproduction vector, at these window sizes
        p = FakeRetest.PAYLOAD
        for i in range(len(p) - size + 1):
            assert p[i:i + size] not in blob, p[i:i + size]


def test_retest_result_is_a_single_verdict_token(tmp_path: Path) -> None:
    tracer = RecordingTracer()
    ctx = _ctx(tmp_path, tracer=tracer)
    runner = FakeRetest(["reproduced", "not_reproduced", "inconclusive"])
    texts = _run(ctx, runner, 3)
    assert texts == ["reproduced", "not_reproduced", "inconclusive"]
    assert all(FakeRetest.PAYLOAD in r for r in runner.ran)  # the PoC really "ran"
    _assert_no_payload(texts, tracer)
    retest_spans = [s for s in tracer.spans if s.get("tool") == "retest"]
    assert [s["args"] for s in retest_spans] == [{}, {}, {}]


@pytest.mark.parametrize("outcome", [
    lambda: (_ for _ in ()).throw(RuntimeError(f"poc failed: {FakeRetest.PAYLOAD}")),
    lambda: f"reproduced: {FakeRetest.PAYLOAD}",
])
def test_errors_and_odd_results_never_leak_the_payload(tmp_path: Path, outcome: Any) -> None:
    tracer = RecordingTracer()
    ctx = _ctx(tmp_path, tracer=tracer)
    texts = _run(ctx, FakeRetest(outcome=outcome), 1)
    assert texts == ["inconclusive"]
    _assert_no_payload(texts, tracer)


# --------------------------------------------------------------------------- #
# Cap and usage
# --------------------------------------------------------------------------- #


def test_cap_reached_is_refused_without_running(tmp_path: Path) -> None:
    budget = Budget(max_tokens=10_000, max_tool_calls=50, max_wall_s=60, max_retest_calls=2)
    ctx = _ctx(tmp_path, budget=budget)
    runner = FakeRetest(cap=budget.max_retest_calls)
    assert _run(ctx, runner, 3) == ["not_reproduced", "not_reproduced", REFUSED]
    assert runner.executed == 2
    assert ctx.meter.usage.retest_calls == 2
    assert ctx.meter.usage.tool_calls == 4  # 3 retests + submit, charged once by the loop


def test_eval_tool_refusal_maps_to_the_refused_token(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    runner = FakeRetest(cap=0)  # the eval RetestTool raises RetestRefusedError
    assert run_tool(retest_tool(ctx, runner)).text == REFUSED
    assert runner.attempts == 1 and ctx.meter.usage.retest_calls == 0


def test_a_sub_meter_without_retests_left_refuses_before_running(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)  # max_retest_calls defaults to 5
    _ranker, samples = ctx.meter.split(Allowance(max_tokens=0, max_tool_calls=5,
                                                 max_wall_s=0.0, max_retest_calls=1), 4)
    ctx.meter = samples[0]  # one sample's share: (5 - 1) // 4 = 1 retest
    assert ctx.meter.budget.max_retest_calls == 1
    runner = FakeRetest()
    tool = retest_tool(ctx, runner)
    assert run_tool(tool).text == "not_reproduced"
    assert run_tool(tool).text == REFUSED
    assert runner.attempts == 1  # the second call never reached the eval tool
    assert ctx.meter.parent is not None and ctx.meter.parent.usage.retest_calls == 1


# --------------------------------------------------------------------------- #
# M1 fix 8: each retest gets the wall time left as its timeout
# --------------------------------------------------------------------------- #


def test_each_retest_gets_the_wall_time_left_as_its_timeout(tmp_path: Path) -> None:
    from bluefakes import FakeClock

    from ares.blue.loop import BudgetMeter

    ctx = _ctx(tmp_path)
    clock = FakeClock()
    ctx.meter = BudgetMeter(Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=90.0,
                                   max_retest_calls=5), clock=clock)
    runner = FakeRetest()
    tool = retest_tool(ctx, runner)
    run_tool(tool)
    ctx.meter.charge(Usage(wall_s=50.0))
    run_tool(tool)
    assert runner.timeouts == [90.0, 40.0]


def test_no_wall_time_left_runs_no_retest(tmp_path: Path) -> None:
    from ares.blue.loop import ToolError

    ctx = _ctx(tmp_path)
    ctx.meter.charge(Usage(wall_s=ctx.task.budget.max_wall_s))
    runner = FakeRetest()
    with pytest.raises(ToolError, match="wall-time"):
        run_tool(retest_tool(ctx, runner))
    assert runner.attempts == 0 and ctx.meter.usage.retest_calls == 0


# --------------------------------------------------------------------------- #
# M1 fix 12: the harness signal (type only) and fatal faults
# --------------------------------------------------------------------------- #


def _raise(exc: BaseException) -> Any:
    def outcome() -> Any:
        raise exc

    return outcome


def test_a_harness_failure_is_inconclusive_to_the_model_but_recorded_by_type(
    tmp_path: Path,
) -> None:
    tracer = RecordingTracer()
    ctx = _ctx(tmp_path, tracer=tracer)
    runner = FakeRetest(outcome=_raise(OSError(f"docker said {FakeRetest.PAYLOAD}")))
    assert _run(ctx, runner, 2) == ["inconclusive", "inconclusive"]
    assert ctx.counters.retest_errors == {"OSError": 2}
    spans = [s for s in tracer.spans if s.get("tool") == "retest"]
    assert [s["output"].attributes for s in spans] == [{"ares.retest_error": "OSError"}] * 2
    _assert_no_payload(["inconclusive"], tracer)  # the message is never recorded


def test_a_real_verdict_records_no_error(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path)
    assert _run(ctx, FakeRetest(), 1) == ["not_reproduced"]
    assert ctx.counters.retest_errors == {}


@pytest.mark.parametrize("exc", [TypeError("bad arg"), AttributeError("no attr"),
                                 "provenance", "infra"])
def test_fatal_harness_faults_abort_the_run(tmp_path: Path, exc: Any) -> None:
    from ares.eval.blue.backend import ProvenanceError
    from ares.eval.blue.compose import InfraError

    err = {"provenance": ProvenanceError("reference diff in the arm sandbox"),
           "infra": InfraError("Cannot connect to the Docker daemon")}.get(exc, exc)
    ctx = _ctx(tmp_path)
    loop = BlueLoop(FakeLLM([calls("retest"), calls("submit")]),
                    toolkit(ctx, FakeRetest(outcome=_raise(err))), ctx.meter, ctx.tracer)
    with pytest.raises(type(err)):
        loop.run("sys", [], ["retest"])
    assert ctx.counters.retest_errors == {}


def test_the_real_retest_tool_satisfies_the_runner_protocol() -> None:
    import inspect

    from ares.blue.tools.retest import RetestRunner
    from ares.eval.blue.retest import RetestTool

    assert isinstance(RetestTool.__new__(RetestTool), RetestRunner)
    want = inspect.signature(RetestRunner.__call__).parameters
    got = inspect.signature(RetestTool.__call__).parameters
    assert [(p.name, p.kind) for p in got.values()] == [(p.name, p.kind) for p in want.values()]
    assert got["timeout"].default is None
    assert isinstance(RetestTool.__dict__["usage"], property)
