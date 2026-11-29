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
from ares.blue.tools.code_graph.queries import neighbors, sort_key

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
