"""Queries over the semantic application graph (design §5.2 "The query tool").

Pure functions over a :class:`~ares.blue.tools.code_graph.model.Graph`: ``find``,
``neighbors``, ``routes_touching``, ``unguarded_routes``, ``siblings``, ``outline``. They
report structure, never a verdict: "no guard edge found" means the extractor found none, not
that a route is vulnerable. Orderings are fixed (by depth or shared features, then by path
and line) so the same graph always gives the same answer.
"""

from __future__ import annotations

import fnmatch
import re
from collections import deque
from dataclasses import dataclass, field

from ares.blue.tools.code_graph import sinks
from ares.blue.tools.code_graph.model import GUARD_KINDS, Edge, Graph, Node

MAX_DEPTH = 8  # routes_touching, unguarded_routes and siblings walk at most this far
CHAIN_EDGES = ("routes_to", "calls")
_DATA_CALL = re.compile(
    r"^(query|get|get_or_404|filter\w*|first\w*|all|add|commit|save\w*|update\w*|delete\w*|"
    r"remove\w*|insert\w*|find\w*|select\w*|where|execute\w*|create\w*|merge|flush|count|"
    r"exists|scalar\w*|toList\w*|include|upsert\w*|destroy\w*)$", re.IGNORECASE)
_PARAM = re.compile(r"\{(\w+)[^}]*\}|<(?:\w+:)?(\w+)>|:(\w+)|\[(\w+)\]")


def sort_key(n: Node) -> tuple[str, int, str]:
    return (n.path, n.line, n.id)


# --------------------------------------------------------------------------- #
# Resolving a reference to nodes
# --------------------------------------------------------------------------- #


def resolve(graph: Graph, ref: str, *, kinds: tuple[str, ...] | None = None,
            limit: int = 10) -> list[Node]:
    """Nodes a reference names: an exact id, a route (``PUT /docs/{id}``), ``Class.method``
    or a plain name (the last identifier segment). Sorted; at most ``limit``."""
    ref = ref.strip()
    pool = [n for n in graph.nodes.values() if kinds is None or n.kind in kinds]
    if ref in graph.nodes and (kinds is None or graph.nodes[ref].kind in kinds):
        return [graph.nodes[ref]]
    exact = [n for n in pool if n.name == ref]
    if not exact:
        exact = [n for n in pool if n.id.endswith(f":{ref}") or n.id.endswith(f"/{ref}")]
    if not exact and "." in ref:
        cls, _, name = ref.rpartition(".")
        exact = [n for n in pool if n.name == name and n.cls.endswith(cls.rsplit(".", 1)[-1])]
    if not exact:
        last = re.split(r"[.:\\/]", ref)[-1]
        exact = [n for n in pool if n.name == last]
    return sorted(exact, key=sort_key)[:limit]


# --------------------------------------------------------------------------- #
# find
# --------------------------------------------------------------------------- #


def path_matches(node_path: str, wanted: str) -> bool:
    w = wanted.strip().strip("/")
    return (node_path == w or node_path.startswith(w + "/") or fnmatch.fnmatch(node_path, w)
            or fnmatch.fnmatch(node_path.rsplit("/", 1)[-1], w))


def find(graph: Graph, *, name: str | None = None, node_kind: str | None = None,
         path: str | None = None) -> list[Node]:
    """Nodes by last identifier segment (a dotted name also filters the qualifier), kind and
    path."""
    out: list[Node] = []
    qual, last = "", ""
    if name:
        parts = re.split(r"\.|::", name.strip())
        last, qual = parts[-1], ".".join(parts[:-1])
    for n in graph.nodes.values():
        if node_kind and n.kind != node_kind:
            continue
        if path and not path_matches(n.path, path):
            continue
        if name:
            if n.kind == "route":
                if last.lower() not in n.name.lower() and name.lower() not in n.name.lower():
                    continue
            elif n.name != last and not n.name.startswith(f"{last}@"):
                continue
            if qual and not (n.cls.endswith(qual.rsplit(".", 1)[-1])
                             or qual.rsplit(".", 1)[-1] in n.path):
                continue
        out.append(n)
    return sorted(out, key=sort_key)


# --------------------------------------------------------------------------- #
# neighbors
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Hop:
    node: Node
    edge: Edge
    direction: str  # out | in
    depth: int


def neighbors(graph: Graph, start: Node, *, edge_kinds: tuple[str, ...] | None = None,
              direction: str = "out", depth: int = 1) -> list[Hop]:
    """Adjacent nodes along ``edge_kinds`` (all when None), breadth first to ``depth``."""
    depth = max(1, min(3, depth))
    seen = {start.id}
    frontier = [start.id]
    hops: list[Hop] = []
    for d in range(1, depth + 1):
        nxt: list[str] = []
        for nid in frontier:
            steps: list[tuple[Edge, str, str]] = []
            if direction in ("out", "both"):
                steps += [(e, e.dst, "out") for e in graph.out_edges(nid, edge_kinds)]
            if direction in ("in", "both"):
                steps += [(e, e.src, "in") for e in graph.in_edges(nid, edge_kinds)]
            for e, other, way in sorted(steps, key=lambda s: (s[0].kind, s[1], s[2])):
                if other in seen or other not in graph.nodes:
                    continue
                seen.add(other)
                nxt.append(other)
                hops.append(Hop(graph.nodes[other], e, way, d))
        frontier = nxt
    return sorted(hops, key=lambda h: (h.depth, h.edge.kind, sort_key(h.node)))


# --------------------------------------------------------------------------- #
# Walking from a route
# --------------------------------------------------------------------------- #


def walk(graph: Graph, root: str, *, max_depth: int = MAX_DEPTH
         ) -> dict[str, tuple[str | None, Edge | None, int]]:
    """Breadth-first reach from ``root`` over ``routes_to`` and ``calls``: node id ->
    (parent id, the edge used, depth). Deterministic (sorted neighbours)."""
    reach: dict[str, tuple[str | None, Edge | None, int]] = {root: (None, None, 0)}
    queue: deque[str] = deque([root])
    while queue:
        cur = queue.popleft()
        depth = reach[cur][2]
        if depth >= max_depth:
            continue
        for e in sorted(graph.out_edges(cur, CHAIN_EDGES), key=lambda e: (e.dst, e.kind)):
            if e.dst not in reach and e.dst in graph.nodes:
                reach[e.dst] = (cur, e, depth + 1)
                queue.append(e.dst)
    return reach


def chain_to(reach: dict[str, tuple[str | None, Edge | None, int]], target: str) -> list[str]:
    path: list[str] = []
    cur: str | None = target
    while cur is not None:
        path.append(cur)
        cur = reach[cur][0]
    return list(reversed(path))


# --------------------------------------------------------------------------- #
# routes_touching
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class RouteChain:
    route: Node
    chain: tuple[str, ...]  # node ids, route first
    via: str  # "touches write" | "uses_dto"
    target: str  # the repository node or dto reached


def routes_touching(graph: Graph, entity: Node) -> list[RouteChain]:
    """Routes whose handler chain reaches a repository that touches ``entity``, or a dto
    mapped to it, with the chain."""
    repos: dict[str, str] = {}
    for e in graph.in_edges(entity.id, ("touches",)):
        repos[e.src] = f"touches {e.op or 'unknown'}"
    dtos = {e.src for e in graph.in_edges(entity.id, ("maps_to",))}
    out: list[RouteChain] = []
    for route in graph.of_kind("route"):
        reach = walk(graph, route.id)
        found: RouteChain | None = None
        best = 10**9
        for nid, (_p, _e, depth) in reach.items():
            if nid in repos and depth < best:
                best = depth
                found = RouteChain(route, tuple(chain_to(reach, nid)), repos[nid], nid)
        if found is None:
            for nid, (_p, _e, _d) in sorted(reach.items(), key=lambda kv: kv[1][2]):
                for e in graph.out_edges(nid, ("uses_dto",)):
                    if e.dst in dtos:
                        found = RouteChain(route, tuple(chain_to(reach, nid)), "uses_dto",
                                           e.dst)
                        break
                if found is not None:
                    break
        if found is not None:
            out.append(found)
    return out


# --------------------------------------------------------------------------- #
# Guards on a path
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class GuardSeen:
    guard: Node
    via: str  # where it was attached: route | handler | class | base | node | global
    evidence: str


def _class_nodes(graph: Graph, name: str) -> list[Node]:
    return [n for n in graph.nodes.values() if n.name == name and n.id in graph.class_ids]


def _inherited_guards(graph: Graph, cls_node: Node, depth: int = 0) -> list[GuardSeen]:
    out: list[GuardSeen] = []
    for e in graph.out_edges(cls_node.id, ("guarded_by",)):
        g = graph.nodes.get(e.dst)
        if g is not None:
            out.append(GuardSeen(g, "class" if depth == 0 else "base", e.evidence))
    if depth < 3:
        for base in [b for b in cls_node.bases.split(",") if b]:
            for bn in _class_nodes(graph, base):
                out.extend(_inherited_guards(graph, bn, depth + 1))
    return out


def guards_on_path(graph: Graph, route: Node, path_ids: tuple[str, ...]) -> tuple[
        list[GuardSeen], bool]:
    """The guards that apply along ``path_ids`` (route first) and whether the route or its
    handler opted out (``anonymous``), which drops the inherited and global ones."""
    seen: list[GuardSeen] = []
    anonymous = any(graph.nodes[i].note == "anonymous" for i in path_ids[:2] if i in graph.nodes)
    for i, nid in enumerate(path_ids):
        node = graph.nodes.get(nid)
        if node is None:
            continue
        via = "route" if i == 0 else ("handler" if i == 1 else "node")
        for e in graph.out_edges(nid, ("guarded_by",)):
            g = graph.nodes.get(e.dst)
            if g is not None:
                seen.append(GuardSeen(g, via, e.evidence))
        if node.cls and not anonymous:
            for cn in _class_nodes(graph, node.cls):
                if cn.path == node.path:
                    seen.extend(_inherited_guards(graph, cn))
    if not anonymous:
        for gg in graph.global_guards:
            g = graph.nodes.get(gg.guard)
            if g is None or gg.path != route.path or gg.line >= route.line:
                continue
            if gg.receiver and route.cls and gg.receiver != route.cls:
                continue
            if gg.prefix and not route.route.startswith(gg.prefix if gg.prefix.startswith("/")
                                                       else "/" + gg.prefix):
                continue
            seen.append(GuardSeen(g, "global", f"{gg.path}:{gg.line}"))
    uniq: dict[tuple[str, str], GuardSeen] = {}
    for s in seen:
        uniq.setdefault((s.guard.id, s.via), s)
    return list(uniq.values()), anonymous


# --------------------------------------------------------------------------- #
# unguarded_routes
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class UnguardedRow:
    route: Node
    chain: tuple[str, ...]
    guards: tuple[GuardSeen, ...]
    unresolved: bool
    anonymous: bool


def sink_targets(graph: Graph, sink: str) -> tuple[set[str], str]:
    """Node ids the sink names: a node (id or name) or the functions that call a callee
    identifier (``executeQuery``, ``os.system``). Returns (ids, how)."""
    ids = {n.id for n in resolve(graph, sink, limit=20)
           if n.kind not in ("route", "config", "guard")}
    if ids:
        # a function that dispatches on the request path stands for each of its branches (the
        # routes reach the branch function, not the dispatcher around it)
        ids |= {n.id for n in graph.nodes.values()
                if any(n.id.startswith(f"{i}[") for i in ids) and n.kind != "route"}
        return ids, "node"  # a node the graph knows: not a callee identifier
    how = "node"
    last = re.split(r"\.|::|->", sink.strip())[-1]
    qual = ".".join(re.split(r"\.|::|->", sink.strip())[:-1])
    for fn_id, sites in graph.callsites.items():
        for cs in sites:
            if cs.name == last and (not qual or cs.qual.endswith(qual.rsplit(".", 1)[-1])
                                    or qual in cs.qual):
                ids.add(fn_id)
                how = "callee"
    return ids, how


def unguarded_routes(graph: Graph, sink: str, guard_kinds: tuple[str, ...] = GUARD_KINDS
                     ) -> list[UnguardedRow]:
    """Routes with a call path to ``sink`` and no guard of ``guard_kinds`` on that path.

    Structural and over-approximate: a guard counts when it is attached to the route, its
    handler, the enclosing class or a base class, a node on the path, or registered globally
    ahead of the route (an ``[AllowAnonymous]``-style opt-out drops the inherited ones)."""
    targets, _how = sink_targets(graph, sink)
    if not targets:
        return []
    rows: list[UnguardedRow] = []
    for route in graph.of_kind("route"):
        reach = walk(graph, route.id)
        hit = min((nid for nid in targets if nid in reach), key=lambda i: (reach[i][2], i),
                  default=None)
        if hit is None:
            continue
        chain = tuple(chain_to(reach, hit))
        guards, anonymous = guards_on_path(graph, route, chain)
        if any(g.guard.guard_kind in guard_kinds for g in guards):
            continue
        rows.append(UnguardedRow(route, chain, tuple(guards), bool(graph.unresolved_security),
                                 anonymous))
    return rows


# --------------------------------------------------------------------------- #
# siblings
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Shape:
    method: str  # read | write | any
    params: tuple[str, ...]  # path-parameter names
    chain: tuple[str, ...]  # node kinds from the handler down
    touches: frozenset[tuple[str, str]]  # (entity name, op)
    body_dto: bool
    callees: frozenset[str]  # data-access callee names at the repository end
    guards: frozenset[str]  # guard kinds present


FEATURES = ("method", "params", "chain", "touches", "body_dto", "callees", "guards")


def route_shape(graph: Graph, route: Node) -> Shape:
    reach = walk(graph, route.id)
    method = "read" if route.method in ("GET", "HEAD", "OPTIONS") else (
        "any" if route.method == "ANY" else "write")
    params = tuple(sorted(next(g for g in m.groups() if g) for m in _PARAM.finditer(route.route)))
    repos = [nid for nid in reach if graph.nodes[nid].kind == "repository"]
    handler = next((e.dst for e in graph.out_edges(route.id, ("routes_to",))), None)
    chain: tuple[str, ...] = ()
    if handler is not None:
        first = min(repos, key=lambda i: (reach[i][2], i), default=None)
        ids = chain_to(reach, first) if first else [route.id, handler]
        chain = tuple(graph.nodes[i].kind for i in ids[1:])
    touches: set[tuple[str, str]] = set()
    callees: set[str] = set()
    for rid in repos:
        for e in graph.out_edges(rid, ("touches",)):
            ent = graph.nodes.get(e.dst)
            if ent is not None:
                touches.add((ent.name, e.op or "unknown"))
        node = graph.nodes[rid]
        owner = rid[:-3] if rid.endswith("@db") else rid  # a carrier stands for its function
        sites = graph.callsites.get(owner, ())
        if "@" in node.name and not rid.endswith("@db"):
            callees.add(node.name.split("@")[0])  # a query site: the executing call
        elif not rid.endswith("@db"):
            callees.add(node.name)  # a repository method
        callees.update(cs.name for cs in sites if _DATA_CALL.match(cs.name))
    body_dto = any(graph.out_edges(nid, ("uses_dto",)) for nid in reach)
    guards, _anon = guards_on_path(graph, route, tuple(chain_to(reach, repos[0])) if repos
                                   else (route.id, *([handler] if handler else [])))
    return Shape(method, params, chain, frozenset(touches), body_dto,
                 frozenset(callees), frozenset(g.guard.guard_kind for g in guards))


@dataclass(frozen=True)
class SiblingRow:
    route: Node
    shared: tuple[str, ...]  # the features that match
    differences: tuple[str, ...]


def siblings(graph: Graph, route: Node) -> list[SiblingRow]:
    """Routes with the shape of ``route``: the same method class and role chain and at least
    one data-access callee or entity in common. Ordered by shared features, then path; each
    row lists the matched features and the differences (facts, not verdicts)."""
    mine = route_shape(graph, route)
    rows: list[SiblingRow] = []
    for other in graph.of_kind("route"):
        if other.id == route.id:
            continue
        theirs = route_shape(graph, other)
        if theirs.method != mine.method or theirs.chain != mine.chain or not mine.chain:
            continue
        if not (mine.callees & theirs.callees or {e for e, _ in mine.touches}
                & {e for e, _ in theirs.touches}):
            continue
        shared: list[str] = []
        diffs: list[str] = []
        for feat in FEATURES:
            a, b = getattr(mine, feat), getattr(theirs, feat)
            if a == b:
                shared.append(feat)
                continue
            if feat == "guards":
                for kind in sorted(a - b):
                    diffs.append(f"guard {kind}: present on {route.name}, absent here")
                for kind in sorted(b - a):
                    diffs.append(f"guard {kind}: absent on {route.name}, present here")
            elif feat in ("touches", "callees"):
                only_here = sorted(b - a)
                only_there = sorted(a - b)
                diffs.append(f"{feat}: here {sorted(b) if b else 'none'}"
                             + (f" (not on {route.name}: {only_here})" if only_here else "")
                             + (f" (missing here: {only_there})" if only_there else ""))
            else:
                diffs.append(f"{feat}: {a} on {route.name}, {b} here")
        rows.append(SiblingRow(other, tuple(shared), tuple(diffs)))
    return sorted(rows, key=lambda r: (-len(r.shared), r.route.path, r.route.line, r.route.id))


# --------------------------------------------------------------------------- #
# siblings without a route (v2.1 fallback)
# --------------------------------------------------------------------------- #

_NOT_A_FUNCTION = ("route", "guard", "config", "entity", "dto")


@dataclass(frozen=True)
class FunctionSibling:
    node: Node
    shared: tuple[str, ...]  # the sensitive callee names both functions call
    guards: tuple[str, ...]  # guard kinds attached to this function itself


def _sensitive(graph: Graph, fn_id: str) -> set[str]:
    return {cs.name for cs in graph.callsites.get(fn_id, ())
            if sinks.classify(cs.name, cs.qual) is not None or _DATA_CALL.match(cs.name)}


def function_siblings(graph: Graph, node: Node) -> list[FunctionSibling]:
    """Functions that call the same sensitive callees (data access, or a sink class of
    :mod:`.sinks`) as ``node``, most shared first; for an application the graph has no route for.
    Structure only: the guard kinds attached to each are listed as a fact, not a verdict."""
    mine = _sensitive(graph, node.id)
    if not mine:
        return []
    rows: list[FunctionSibling] = []
    for other_id in graph.callsites:
        other = graph.nodes.get(other_id)
        if other is None or other.id == node.id or other.kind in _NOT_A_FUNCTION \
                or other.id in graph.class_ids:
            continue
        shared = mine & _sensitive(graph, other_id)
        if shared:
            guards = {graph.nodes[e.dst].guard_kind for e in graph.out_edges(other_id,
                                                                             ("guarded_by",))
                      if e.dst in graph.nodes}
            rows.append(FunctionSibling(other, tuple(sorted(shared)), tuple(sorted(guards))))
    return sorted(rows, key=lambda r: (-len(r.shared), r.node.path, r.node.line, r.node.id))


@dataclass(frozen=True)
class ColocatedRoute:
    route: Node
    reaches: tuple[str, ...]  # `class:callee` of the sensitive calls its handler chain reaches
    guards: tuple[str, ...]  # `kind:name` of the guards on its path


def colocated_routes(graph: Graph, route: Node, limit: int = 12
                     ) -> tuple[str, list[ColocatedRoute]]:
    """The other routes served by the same function (a hand-rolled dispatcher: the branches of one
    handler) or, failing that, by the same class in the same file, with the sensitive calls each
    reaches and the guards on it. Shape-based ``siblings`` needs data-access nodes to compare; an
    application with none (files, processes, in-memory state) has only this to go on. Returns the
    scope's description and at most ``limit`` rows."""
    handler = next((e.dst for e in graph.out_edges(route.id, ("routes_to",))), None)
    if handler is not None and "[" in handler:
        scope = handler.rsplit("[", 1)[0]
        label = f"the same handler ({graph.nodes[handler].name.split('[')[0]})"

        def same(other: Node) -> bool:
            h = next((e.dst for e in graph.out_edges(other.id, ("routes_to",))), "")
            return h.startswith(scope + "[")
    elif route.cls:
        label = f"the same class ({route.cls})"

        def same(other: Node) -> bool:
            return other.path == route.path and other.cls == route.cls
    else:
        return "", []
    rows: list[ColocatedRoute] = []
    for other in graph.of_kind("route"):
        if other.id == route.id or not same(other):
            continue
        reach = walk(graph, other.id)
        found: dict[str, None] = {}
        for nid in sorted(reach):
            for cs in graph.callsites.get(nid, ()):
                cls = sinks.classify(cs.name, cs.qual)
                if cls is not None and cls != "access-check":
                    found[f"{cls}:{cs.qual + '.' if cs.qual else ''}{cs.name}"] = None
        outs = [e.dst for e in graph.out_edges(other.id, ("routes_to",))]
        guards, _anon = guards_on_path(graph, other, (other.id, *outs))
        rows.append(ColocatedRoute(other, tuple(found)[:4],
                                   tuple(sorted({f"{g.guard.guard_kind}:{g.guard.name}"
                                                 for g in guards}))))
    return label, rows[:limit]


def authn_only_routes(graph: Graph, sink: str) -> list[UnguardedRow]:
    """Routes that reach ``sink`` with an authentication guard but no authorization or ownership
    guard on the path: ``unguarded_routes`` counts authentication as a guard by default, which
    hides these when the sink is an execution or write operation."""
    default = {r.route.id for r in unguarded_routes(graph, sink)}
    return [r for r in unguarded_routes(graph, sink, ("authz", "ownership"))
            if r.route.id not in default]


# --------------------------------------------------------------------------- #
# outline
# --------------------------------------------------------------------------- #


def outline(graph: Graph, path: str) -> list[Node]:
    return sorted((n for n in graph.nodes.values() if n.path == path), key=sort_key)


@dataclass
class Shown:
    """The ``(path, line)`` of every node a result displayed (the sweep arm accepts them as
    triage targets)."""

    items: list[tuple[str, int]] = field(default_factory=list)
