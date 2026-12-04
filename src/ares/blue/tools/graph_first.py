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

Blue v2.2 (``graph_first_tools(..., lexical_search=True)``; the default gate is round 3's): the
agent may first run ONE ``search`` (over the report's own words, so a report that names no route or
sink still gets its symptom search). That one search passes; until a ``graph_query`` has run, a
second ``search``, ``read`` and ``read_many`` are refused as before (same bound), with a message
that says whether the one search is still available.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.v2_diag import V2Diagnostics

GATED = ("read", "read_many")
SEARCH = "search"
MAX_REFUSALS = 2
MESSAGE = (
    "refused: run one graph_query before you read files. Start with kind=find on the reported "
    "route, handler or sink (name=...), then look at its guards and the routes with the same "
    "shape (kind=siblings, route=...; kind=unguarded_routes, sink=...). Its rows show the route, "
    "handler and sink path and the guards on it, so you read the right files first. Rows are "
    "leads to read, never findings. Then read.")


MESSAGE_LEXICAL_FIRST = (
    "refused: look at the structure of the code before you read files. You may run ONE search "
    "over the report's own words first (the symptom, and the names and strings it uses); then run "
    "one graph_query (kind=find on the route, handler or sink the report or that search points to "
    "(name=...), then its guards or siblings). Its rows show the route, handler and sink path and "
    "the guards on it, so you read the right files. Rows are leads to read, never findings. Then "
    "read.")
MESSAGE_LEXICAL_USED = (
    "refused: your one search is used; run one graph_query before you read files or search "
    "again. Start with kind=find on the route, handler or sink the report or your search pointed "
    "to (name=...), then look at its guards and the routes with the same shape (kind=siblings, "
    "route=...; kind=unguarded_routes, sink=...). Its rows show the route, handler and sink path "
    "and the guards on it, so you read the right files. Rows are leads to read, never findings. "
    "Then read.")


@dataclass
class GateState:
    refusals: int = 0
    searches: int = 0  # v2.2: searches that passed the gate before the first graph_query (max one)


def graph_first_tools(tools: dict[str, BlueTool], diag: V2Diagnostics, *,
                      max_refusals: int = MAX_REFUSALS, state: GateState | None = None,
                      lexical_search: bool = False) -> dict[str, BlueTool]:
    """``tools`` with ``read`` and ``read_many`` gated until a ``graph_query`` has run.

    ``lexical_search`` (v2.2): ONE ``search`` is let through before the first ``graph_query``, and
    ``search`` is gated like the reads from its second call on. Off (the default): ``search`` is
    never gated and the refusal text is :data:`MESSAGE`, exactly as in the round-3 arms."""
    if "graph_query" not in tools:
        return tools
    state = state if state is not None else GateState()
    out = dict(tools)

    def wrap(tool: BlueTool) -> BlueTool:
        inner = tool.fn
        lexical = lexical_search and tool.name == SEARCH

        def run(args: BaseModel) -> ToolOutput | str:
            if state.refusals < max_refusals and not sum(diag.graph_queries.values()):
                if lexical and state.searches == 0:
                    state.searches = 1  # the one search before the first graph_query
                    diag.graph_gate["lexical_searches"] = 1
                    return inner(args)
                state.refusals += 1
                diag.graph_gate["refusals"] += 1
                text = MESSAGE
                if lexical_search:
                    text = MESSAGE_LEXICAL_USED if state.searches else MESSAGE_LEXICAL_FIRST
                raise ToolError(text, attributes={"ares.v2.graph_gate": True})
            return inner(args)

        return replace(tool, fn=run)

    for name in (*GATED, *((SEARCH,) if lexical_search else ())):
        if name in out:
            out[name] = wrap(out[name])
    return out
