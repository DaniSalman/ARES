"""The LangGraph adapter behind BlueLoop (task 3.2b, ADR 0004)."""

from __future__ import annotations

from typing import Any

import pytest
from bluefakes import calls, echo_tool, exit_tool

from ares.blue import graph, loop
from ares.blue.loop import BlueLoop, BudgetMeter, FakeLLM, LoopCore
from ares.eval.blue.protocol import Budget


def _loop(script: list, max_tool_calls: int = 20) -> BlueLoop:
    meter = BudgetMeter(Budget(max_tokens=10_000, max_tool_calls=max_tool_calls, max_wall_s=60))
    return BlueLoop(FakeLLM(script), [echo_tool(), exit_tool()], meter)


def test_the_loop_is_a_langgraph_state_graph() -> None:
    bl = _loop([])
    core = LoopCore(bl, "sys", bl.tools, frozenset({"submit"}))
    compiled = graph.build_graph(core)
    assert type(compiled).__module__.startswith("langgraph")
    assert {"model", "tools"} <= set(compiled.get_graph().nodes)


def test_blue_loop_runs_through_the_graph(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    real = graph.build_graph

    def spy(core: LoopCore) -> Any:
        seen.append(core)
        return real(core)

    monkeypatch.setattr(graph, "build_graph", spy)
    out = _loop([calls("echo"), calls("submit")]).run("sys", [], ["echo"])
    assert out.stopped_by == "submit" and len(seen) == 1
    assert loop.drive is graph.drive


def test_recursion_limit_never_cuts_a_run_short() -> None:
    # Two nudged replies between every tool call: the worst case per tool call.
    from bluefakes import say

    script = [s for _ in range(10) for s in (say(), say(), calls("echo"))]
    out = _loop(script, max_tool_calls=10).run("sys", [], ["echo"])
    assert out.stopped_by == "budget"
