"""The toolkit builder (tasks 2.1-2.5): tool families from ``RemediationTask.tools``."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from bluefakes import FakeClock, FakeRetest, FakeSandbox, RecordingTracer, calls, make_ctx

from ares.blue.loop import Allowance, BlueLoop, BudgetMeter, FakeLLM, NullTracer
from ares.blue.tools import ToolCounters, toolkit
from ares.blue.tools.retest import REFUSED
from ares.eval.blue.protocol import BASE_TOOLS, Budget

_SUBMIT = {"final_report": "fixed", "finding_verdict": "fixed"}


def test_base_families_map_to_tools_and_submit_is_always_offered(tmp_path: Path) -> None:
    tools = toolkit(make_ctx(tmp_path))
    assert sorted(tools) == ["edit", "list", "read", "run_tests", "search", "shell", "submit",
                             "write"]
    assert {t.kind for t in tools.values()} == set(tools)  # trace kind = tool name


def test_retest_family_adds_retest(tmp_path: Path) -> None:
    tools = toolkit(make_ctx(tmp_path, tools=BASE_TOOLS | {"retest"}), FakeRetest())
    assert "retest" in tools and tools["retest"].kind == "retest"


def test_code_graph_is_refused_until_built(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="code_graph"):
        toolkit(make_ctx(tmp_path, tools=BASE_TOOLS | {"code_graph"}))


# --------------------------------------------------------------------------- #
# M1 fix 7: one meter and one tracer per context
# --------------------------------------------------------------------------- #


def test_toolkit_tools_are_bound_to_their_context(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path)
    assert all(t.context is ctx for t in toolkit(ctx).values())


def test_loop_refuses_tools_bound_to_another_meter_or_tracer(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, tracer=RecordingTracer())
    tools = toolkit(ctx)
    with pytest.raises(ValueError, match="different meter or tracer"):
        BlueLoop(FakeLLM([]), tools, BudgetMeter(ctx.task.budget), ctx.tracer)
    with pytest.raises(ValueError, match="different meter or tracer"):
        BlueLoop(FakeLLM([]), tools, ctx.meter, NullTracer())
    with pytest.raises(ValueError, match="different meter or tracer"):  # a sub-meter too
        BlueLoop(FakeLLM([]), tools, ctx.meter.carve(Budget(max_tokens=1, max_tool_calls=1,
                                                            max_wall_s=1.0)), ctx.tracer)


def test_loop_takes_meter_and_tracer_from_the_context(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, tracer=RecordingTracer())
    for loop in (BlueLoop.for_context(FakeLLM([]), ctx, toolkit(ctx)),
                 BlueLoop(FakeLLM([]), toolkit(ctx))):  # inferred from the tools
        assert loop.meter is ctx.meter and loop.tracer is ctx.tracer
    with pytest.raises(ValueError, match="needs a meter"):
        BlueLoop(FakeLLM([]), [])


def test_a_samples_carved_meter_enforces_its_own_retest_cap_and_wall_clamp(
    tmp_path: Path,
) -> None:
    """Each sample runs on its own context: the shell timeout is clamped to the
    sample's wall share and retest to the sample's retest share, not the root's."""
    box = FakeSandbox()
    root_ctx = make_ctx(tmp_path, tools=BASE_TOOLS | {"retest"}, sandbox=box,
                        budget=Budget(max_tokens=100_000, max_tool_calls=100, max_wall_s=100.0,
                                      max_retest_calls=5))
    root_ctx.meter = BudgetMeter(root_ctx.task.budget, clock=FakeClock())
    _ranker, samples = root_ctx.meter.split(
        Allowance(max_tokens=0, max_tool_calls=4, max_wall_s=0.0, max_retest_calls=1), 4)
    sample_ctx = replace(root_ctx, meter=samples[0], counters=ToolCounters())
    assert (samples[0].budget.max_wall_s, samples[0].budget.max_retest_calls) == (25.0, 1)
    runner = FakeRetest()
    llm = FakeLLM([calls(("shell", {"cmd": "make", "timeout": 60})), calls("retest"),
                   calls("retest"), calls(("submit", _SUBMIT))])
    loop = BlueLoop.for_context(llm, sample_ctx, toolkit(sample_ctx, runner), agent="sample-0")
    out = loop.run("sys", [], ["shell", "retest"])
    assert out.stopped_by == "submit"
    assert box.calls[0][1] == 25.0  # clamped to the sample's wall, not the root's 100 s
    texts = [m["content"] for m in out.messages if m["role"] == "tool"]
    assert texts[1] == "not_reproduced" and texts[2] == REFUSED
    assert runner.attempts == 1  # the second retest never reached the eval tool
    assert root_ctx.meter.usage.retest_calls == 1 and samples[1].remaining().retest_calls == 1
