"""The LangGraph adapter for :class:`ares.blue.loop.BlueLoop` (task 3.2b, ADR 0004).

The model <-> tools cycle is a LangGraph ``StateGraph``: a ``model`` node
(:meth:`LoopCore.model_step`), a ``tools`` node (:meth:`LoopCore.tools_step`)
and conditional edges that end the graph once ``stopped_by`` is set. All loop
behaviour (budget, nudges, refusals, caps) lives in the framework-agnostic
:class:`~ares.blue.loop.LoopCore`; only this module depends on LangGraph, so a
change of foundation touches nothing else (ADR 0004, "Consequences").
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from langgraph.graph import END, START, StateGraph

if TYPE_CHECKING:
    from ares.blue.loop import LoopCore, LoopState

MODEL, TOOLS = "model", "tools"


# Route functions take a plain mapping: LangGraph resolves their type hints at
# runtime, and LoopState is imported only for type checking (no import cycle).
def _after_model(state: Mapping[str, Any]) -> str:
    if state.get("stopped_by"):
        return END
    return TOOLS if state.get("pending") else MODEL  # no tool call: nudged, ask again


def _after_tools(state: Mapping[str, Any]) -> str:
    return END if state.get("stopped_by") else MODEL


def build_graph(core: LoopCore) -> Any:
    """The compiled model <-> tools graph for one loop run."""
    from ares.blue.loop import LoopState

    graph = StateGraph(LoopState)
    graph.add_node(MODEL, core.model_step)
    graph.add_node(TOOLS, core.tools_step)
    graph.add_edge(START, MODEL)
    graph.add_conditional_edges(MODEL, _after_model, {TOOLS: TOOLS, MODEL: MODEL, END: END})
    graph.add_conditional_edges(TOOLS, _after_tools, {MODEL: MODEL, END: END})
    return graph.compile()


def recursion_limit(core: LoopCore) -> int:
    """A super-step bound the budget always reaches first.

    Every tools step spends at least one tool call, and at most
    ``MAX_NO_TOOL_REPLIES - 1`` nudged model steps can come between two tools
    steps, so a run takes at most ``(MAX_NO_TOOL_REPLIES + 1) * (calls + 1)``
    super-steps.
    """
    from ares.blue.loop import MAX_NO_TOOL_REPLIES

    calls = core.loop.meter.remaining().tool_calls
    return (MAX_NO_TOOL_REPLIES + 1) * (calls + 2) + 10


def drive(core: LoopCore, state: LoopState) -> LoopState:
    """Run the graph from ``state`` until a stop condition; return the final state."""
    from ares.blue.privacy import no_langsmith

    with no_langsmith():  # the loop state holds prompts and workspace code
        final: LoopState = build_graph(core).invoke(
            state, config={"recursion_limit": recursion_limit(core)})
    return final
