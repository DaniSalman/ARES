"""The graph-first gate: one ``graph_query`` before the first file is read (round-2 tuning, item 5).

Round 1: ``ares-blue-v2`` made a ``graph_query`` in 6 of its 27 runs (6 queries in all) although
the graph was built and the tool offered, while the sweep arm, whose Sweep phase names it,
queried in 27 of 27. The v2 Localize step is told to start with one ``graph_query`` (route to
sink, guards on the path, siblings) and this gate enforces it: until a ``graph_query`` has run,
``read`` and ``read_many`` answer with one refusal that says what to query and why. It wraps the
frozen tools' callables (name, kind, description and argument schema unchanged), is bounded
(``max_refusals``, then the gate opens, so it can never block a run), is open from the start when
no ``graph_query`` is offered (the graph is off or unavailable), and reads nothing but the
diagnostics' own count of graph queries. ``search``, ``list`` and ``shell`` are not gated: the
agent can still look around; what it may not do is read code before it has looked at the
structure once.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.v2_diag import V2Diagnostics

GATED = ("read", "read_many")
MAX_REFUSALS = 2
MESSAGE = (
    "refused: run one graph_query before you read files. Start with kind=find on the reported "
    "route, handler or sink (name=...), then look at its guards and the routes with the same "
    "shape (kind=siblings, route=...; kind=unguarded_routes, sink=...). Its rows show the route, "
    "handler and sink path and the guards on it, so you read the right files first. Rows are "
    "leads to read, never findings. Then read.")


@dataclass
class GateState:
    refusals: int = 0


def graph_first_tools(tools: dict[str, BlueTool], diag: V2Diagnostics, *,
                      max_refusals: int = MAX_REFUSALS, state: GateState | None = None
                      ) -> dict[str, BlueTool]:
    """``tools`` with ``read`` and ``read_many`` gated until a ``graph_query`` has run."""
    if "graph_query" not in tools:
        return tools
    state = state if state is not None else GateState()
    out = dict(tools)

    def wrap(tool: BlueTool) -> BlueTool:
        inner = tool.fn

        def run(args: BaseModel) -> ToolOutput | str:
            if state.refusals < max_refusals and not sum(diag.graph_queries.values()):
                state.refusals += 1
                diag.graph_gate["refusals"] += 1
                raise ToolError(MESSAGE, attributes={"ares.v2.graph_gate": True})
            return inner(args)

        return replace(tool, fn=run)

    for name in GATED:
        if name in out:
            out[name] = wrap(out[name])
    return out
