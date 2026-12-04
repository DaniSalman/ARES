"""The optional repo map (design §5.3, task 3.12).

Appended to the first user message when ``repo_map`` is on: for each identifier or route path
that appears BOTH in the report text and as a node of the graph, its kind, location and at most
five neighbours (kind and location only), and for a route its method, path and handler. At most
60 lines and 3 KiB; no code; built from the workspace graph and the report only (no oracle,
retest or case information: the seed set is the report's identifiers, which the agent has
anyway). An empty map (the report names nothing indexed) is the empty string, so the first
message is then the same as for ``graph`` alone.
"""

from __future__ import annotations

import re

from ares.blue.tools.code_graph.model import Graph, Node
from ares.blue.tools.code_graph.queries import guards_on_path, neighbors, sort_key

MAX_LINES = 60
MAX_BYTES = 3 * 1024
MAX_NEIGHBOURS = 5
HEADER = "Repo map (harness-made from the report and the code graph; structure only):"
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PATH = re.compile(r"/[A-Za-z0-9_\-./{}:<>\[\]$]+")


def _mentions(report: str) -> tuple[set[str], set[str]]:
    idents = set(_IDENT.findall(report))
    paths = {p.rstrip(".,;:)") for p in _PATH.findall(report)}
    return idents, {p for p in paths if len(p) > 1}


def _loc(n: Node) -> str:
    return f"{n.path}:{n.line}"


def build_repo_map(report: str, graph: Graph, *, max_lines: int = MAX_LINES,
                   max_bytes: int = MAX_BYTES) -> str:
    """The repo map for ``report`` over ``graph`` ("" when the report names nothing indexed)."""
    if graph.status.startswith("unavailable") or not graph.nodes:
        return ""
    idents, paths = _mentions(report)
    picked: list[Node] = []
    for n in sorted(graph.nodes.values(), key=sort_key):
        if n.kind in ("guard", "config"):
            continue
        if n.kind == "route":
            if n.route in paths or any(n.route.startswith(p) or p.startswith(n.route)
                                       for p in paths if len(p) > 3 and n.route != "/"):
                picked.append(n)
        elif n.name in idents and not n.name.startswith("<"):
            picked.append(n)
    lines: list[str] = []
    for n in picked:
        if n.kind == "route":
            handler = next((graph.nodes[e.dst] for e in graph.out_edges(n.id, ("routes_to",))
                            if e.dst in graph.nodes), None)
            head = f"route {n.method} {n.route} ({_loc(n)})" + (
                f" -> {handler.name} ({_loc(handler)})" if handler is not None else "")
        else:
            head = f"{n.kind} {n.name} ({_loc(n)})"
        lines.append(head)
        hops = neighbors(graph, n, direction="both", depth=1)
        for h in hops[:MAX_NEIGHBOURS]:
            lines.append(f"  {h.direction} {h.edge.kind}: {h.node.kind} {_loc(h.node)}")
    if not lines:
        return ""
    out: list[str] = [HEADER]
    used = len(HEADER.encode("utf-8")) + 1
    for ln in lines:
        size = len(ln.encode("utf-8")) + 1
        if len(out) >= max_lines or used + size > max_bytes:
            break
        out.append(ln)
        used += size
    return "\n".join(out)


ROUTE_HEADER = "Route map (harness-made from the code graph; structure only):"
ROUTE_LINES = 30
ROUTE_BYTES = 2 * 1024


def build_route_table(graph: Graph, *, max_lines: int = ROUTE_LINES,
                      max_bytes: int = ROUTE_BYTES) -> str:
    """A compact route table for the first message when the report names nothing the graph
    knows (round-2 tuning, item 5): one line per route (``METHOD path (file:line) -> handler
    (file:line) | guards: names or none found``), in the graph's fixed order, at most
    ``max_lines`` lines and ``max_bytes`` bytes, with a closing line counting the routes left
    out. No code, no ranking: "none found" is what the extractor found, not a finding. The empty
    string when the graph is unavailable or has no route."""
    if graph.status.startswith("unavailable") or not graph.nodes:
        return ""
    routes = [n for n in sorted(graph.nodes.values(), key=sort_key) if n.kind == "route"]
    if not routes:
        return ""
    lines: list[str] = []
    for n in routes:
        outs = [graph.nodes[e.dst] for e in graph.out_edges(n.id, ("routes_to",))
                if e.dst in graph.nodes]
        handler = outs[0] if outs else None
        guards, anonymous = guards_on_path(graph, n, (n.id, *(h.id for h in outs)))
        names = sorted({g.guard.name for g in guards})
        shown = "anonymous" if anonymous else (", ".join(names) if names else "none found")
        lines.append(f"{n.method} {n.route} ({_loc(n)})"
                     + (f" -> {handler.name} ({_loc(handler)})" if handler is not None else "")
                     + f" | guards: {shown}")
    out: list[str] = [ROUTE_HEADER]
    used = len(ROUTE_HEADER.encode("utf-8")) + 1
    taken = 0
    for ln in lines:
        size = len(ln.encode("utf-8")) + 1
        if len(out) >= max_lines - 1 or used + size > max_bytes - 80:
            break
        out.append(ln)
        used += size
        taken += 1
    if taken < len(lines):
        out.append(f"[{len(lines) - taken} more route(s): use graph_query find]")
    return "\n".join(out)
