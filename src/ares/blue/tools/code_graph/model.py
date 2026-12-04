"""The semantic application graph: closed node and edge kinds (design §5.2).

Structure, never a verdict. Every edge carries its evidence (``path:line``) and a confidence:
``syntactic`` (read off a parse: a decorator, an attribute, a resolved call), ``inferred`` (a
naming or convention heuristic) or ``lexical`` (the regex fallback). A node whose role was
decided by a naming convention is ``inferred``. The graph is a pure function of the workspace
file contents: :meth:`Graph.digest` is the sha256 of its canonical sorted node and edge lists.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field

NODE_KINDS: tuple[str, ...] = ("route", "handler", "service", "repository", "dto", "entity",
                               "guard", "config", "symbol")
EDGE_KINDS: tuple[str, ...] = ("routes_to", "calls", "uses_dto", "maps_to", "touches",
                               "guarded_by")
CONFIDENCES: tuple[str, ...] = ("syntactic", "inferred", "lexical")
GUARD_KINDS: tuple[str, ...] = ("authn", "authz", "ownership")
OPS: tuple[str, ...] = ("read", "write", "unknown")


@dataclass(frozen=True, order=True)
class Node:
    """One node. ``id`` is ``path:qualified-name`` (a route: ``path:METHOD /template``)."""

    id: str
    kind: str
    name: str
    path: str
    line: int
    end: int = 0
    lang: str = ""
    confidence: str = "syntactic"
    evidence: str = ""  # why this kind: "decorator @app.get", "name *Service", ...
    cls: str = ""  # enclosing class (qualified name part)
    method: str = ""  # route: HTTP method (GET, POST, ..., ANY)
    route: str = ""  # route: path template
    framework: str = ""  # route: flask, fastapi, django, express, nest, aspnet, spring, laravel
    guard_kind: str = ""  # guard: authn | authz | ownership
    note: str = ""  # "anonymous" (an explicit opt-out of a guard), "unresolved-security"
    bases: str = ""  # class nodes: the simple names of its base classes and interfaces

    def __post_init__(self) -> None:
        if self.kind not in NODE_KINDS:
            raise ValueError(f"unknown node kind {self.kind!r}")
        if self.confidence not in CONFIDENCES:
            raise ValueError(f"unknown confidence {self.confidence!r}")
        if self.kind == "guard" and self.guard_kind not in GUARD_KINDS:
            raise ValueError(f"a guard node needs a guard kind, got {self.guard_kind!r}")


@dataclass(frozen=True, order=True)
class Edge:
    kind: str
    src: str
    dst: str
    evidence: str  # path:line
    confidence: str = "syntactic"
    op: str = ""  # touches: read | write | unknown

    def __post_init__(self) -> None:
        if self.kind not in EDGE_KINDS:
            raise ValueError(f"unknown edge kind {self.kind!r}")
        if self.confidence not in CONFIDENCES:
            raise ValueError(f"unknown confidence {self.confidence!r}")


@dataclass(frozen=True)
class Ref:
    """An unresolved reference the linker resolves across files by name.

    ``kind``: ``call`` (src function calls ``name`` on ``qual``), ``routes_to`` (a route to
    the handler named ``name``), ``uses_dto`` (a function's parameter or return type
    ``name``), ``maps_to`` (a dto type ``src_name`` mapped to an entity ``name``),
    ``guard_fn`` (a route or function guarded by the function named ``name``).
    """

    kind: str
    src: str
    name: str
    line: int
    path: str
    qual: str = ""
    cls: str = ""  # the enclosing class of the caller (for qualifier resolution)
    confidence: str = "inferred"
    src_name: str = ""
    op: str = ""


@dataclass(frozen=True)
class CallSite:
    """A call inside a function, kept for ``unguarded_routes`` sinks named by callee."""

    fn: str  # node id of the enclosing function
    name: str  # last identifier segment
    qual: str  # textual qualifier
    line: int


@dataclass(frozen=True)
class GlobalGuard:
    """A guard that applies to the routes registered after it (``app.use(auth)``)."""

    guard: str  # guard node id
    path: str  # file whose routes it covers
    line: int
    prefix: str  # path prefix it applies to ("" = all)
    receiver: str = ""  # the router/app variable it was registered on ("" = any)


@dataclass
class LangStat:
    """Per language: the extractor used and the files parsed out of the files seen."""

    extractor: str = ""
    seen: int = 0
    parsed: int = 0
    regex: int = 0  # files covered by the lexical fallback


@dataclass
class Graph:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: tuple[Edge, ...] = ()
    callsites: dict[str, tuple[CallSite, ...]] = field(default_factory=dict)
    global_guards: tuple[GlobalGuard, ...] = ()
    langs: dict[str, LangStat] = field(default_factory=dict)
    not_indexed: dict[str, int] = field(default_factory=dict)  # language -> files
    status: str = "ok"  # ok | partial | unavailable:<reason>
    unresolved_security: tuple[str, ...] = ()  # config node ids with unresolved security
    class_ids: frozenset[str] = frozenset()  # ids of the nodes that are classes
    _out: dict[str, list[Edge]] = field(default_factory=dict, repr=False)
    _in: dict[str, list[Edge]] = field(default_factory=dict, repr=False)

    def index(self) -> None:
        out: dict[str, list[Edge]] = defaultdict(list)
        inc: dict[str, list[Edge]] = defaultdict(list)
        for e in self.edges:
            out[e.src].append(e)
            inc[e.dst].append(e)
        self._out, self._in = dict(out), dict(inc)

    def out_edges(self, node_id: str, kinds: tuple[str, ...] | None = None) -> list[Edge]:
        return [e for e in self._out.get(node_id, ()) if kinds is None or e.kind in kinds]

    def in_edges(self, node_id: str, kinds: tuple[str, ...] | None = None) -> list[Edge]:
        return [e for e in self._in.get(node_id, ()) if kinds is None or e.kind in kinds]

    def of_kind(self, kind: str) -> list[Node]:
        return sorted((n for n in self.nodes.values() if n.kind == kind), key=lambda n: n.id)

    @property
    def partial(self) -> bool:
        return self.status == "partial"

    def counts(self) -> tuple[dict[str, int], dict[str, int]]:
        nodes: dict[str, int] = {}
        for n in self.nodes.values():
            nodes[n.kind] = nodes.get(n.kind, 0) + 1
        edges: dict[str, int] = {}
        for e in self.edges:
            edges[e.kind] = edges.get(e.kind, 0) + 1
        return dict(sorted(nodes.items())), dict(sorted(edges.items()))

    def digest(self) -> str:
        """sha256 of the canonical sorted node and edge lists (no timings, no extractor
        names): equal trees give equal digests."""
        payload = {
            "nodes": [asdict(n) for n in sorted(self.nodes.values())],
            "edges": [asdict(e) for e in sorted(self.edges)],
            "callsites": {k: [asdict(c) for c in v] for k, v in sorted(self.callsites.items())},
            "global_guards": [asdict(g) for g in self.global_guards],
        }
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()
