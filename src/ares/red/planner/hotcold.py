"""Structural hot/cold classification of one run's exploration graph.

Spec: ``openspec/changes/add-v2-hotcold-core/specs/red-graph-memory/spec.md``.

The rules follow ARTEX as read at ``BaaRai/ARTEX@e38f58d`` (``agent/coldgraph.go``),
whose logic is identical at the fork point shared with ``jiwoochris/artex-global``
(provenance labels [BaaRai@pin] / [both-pins]; not claimed as original upstream). This
is an independent Python implementation, not a port of upstream code.

* A node is **hot** if it is a live intent, an ancestor of a live intent along any
  lineage relation except ``covers``, or a direct child of a live intent.
* A node is **structurally cold** if its kind is intent or fact (any state, including
  ``origin`` and ``dismissed`` facts) and it is not hot.
* A structurally cold node becomes **eligible** for summarization once it has been
  continuously cold for at least ``r`` planner rounds (default 6), tracked by a
  per-node cold-since round stamp.

Everything here is pure: no storage, no model, no network. Edges use the ARES
convention ``(relation, parent_id, child_id)`` with the parent being the upstream
or evidence node, the same direction as ARTEX's ``Link(from, rel, to)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

__all__ = [
    "COVERS",
    "DEFAULT_R",
    "FOLDABLE_KINDS",
    "LIVE_INTENT_STATES",
    "Edge",
    "Node",
    "advance_cold_since",
    "eligible",
    "hot_set",
    "is_live_intent",
    "structural_cold",
]

#: The summary-membership relation. It is a view layer, never causal lineage, so it
#: never carries heat. (The relation itself arrives with a later change.)
COVERS = "covers"

#: Intent states that keep their ancestry hot. ``paused`` may still resume.
LIVE_INTENT_STATES = frozenset({"open", "running", "paused"})

#: The only node kinds that can ever be cold (and later folded into a summary).
FOLDABLE_KINDS = frozenset({"intent", "fact"})

#: Continuous-cold rounds required before a node is eligible.
DEFAULT_R = 6

_INTENT = "intent"


@dataclass(frozen=True, slots=True)
class Node:
    """An exploration node as the classifier sees it. ``kind`` and ``state`` are plain
    strings (``StrEnum`` members such as ``NodeKind.INTENT`` compare equal)."""

    id: int
    kind: str
    state: str | None = None


@dataclass(frozen=True, slots=True)
class Edge:
    """A lineage edge: ``parent_id`` is upstream of ``child_id``."""

    relation: str
    parent_id: int
    child_id: int


def is_live_intent(node: Node) -> bool:
    """True when ``node`` is an intent in ``open``, ``running`` or ``paused``."""
    return node.kind == _INTENT and node.state in LIVE_INTENT_STATES


def _adjacency(
    nodes: Mapping[int, Node], edges: Iterable[Edge]
) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Return ``(parents_of, children_of)`` over non-``covers`` edges whose endpoints
    are both known nodes."""
    parents_of: dict[int, list[int]] = {}
    children_of: dict[int, list[int]] = {}
    for edge in edges:
        if edge.relation == COVERS:
            continue
        if edge.parent_id not in nodes or edge.child_id not in nodes:
            continue
        parents_of.setdefault(edge.child_id, []).append(edge.parent_id)
        children_of.setdefault(edge.parent_id, []).append(edge.child_id)
    return parents_of, children_of


def _index(nodes: Iterable[Node]) -> dict[int, Node]:
    return {node.id: node for node in nodes}


def hot_set(nodes: Iterable[Node], edges: Iterable[Edge]) -> frozenset[int]:
    """Ids of hot nodes: live intents, all their ancestors (every relation except
    ``covers``), and their direct children."""
    by_id = _index(nodes)
    parents_of, children_of = _adjacency(by_id, edges)
    live = [node_id for node_id, node in by_id.items() if is_live_intent(node)]

    hot: set[int] = set()
    pending = list(live)
    while pending:  # iterative upward walk; the visited set also tolerates cycles
        node_id = pending.pop()
        if node_id in hot:
            continue
        hot.add(node_id)
        pending.extend(parents_of.get(node_id, ()))

    for node_id in live:  # a live intent's fresh output stays hot (one level only)
        hot.update(children_of.get(node_id, ()))
    return frozenset(hot)


def structural_cold(nodes: Iterable[Node], hot: Iterable[int]) -> frozenset[int]:
    """Ids of intent and fact nodes (any state) that are not hot."""
    hot_ids = frozenset(hot)
    return frozenset(
        node.id
        for node in _index(nodes).values()
        if node.kind in FOLDABLE_KINDS and node.id not in hot_ids
    )


def advance_cold_since(
    cold: Iterable[int], previous: Mapping[int, int], round_no: int
) -> dict[int, int]:
    """Return the cold-since stamps for ``round_no``.

    A newly cold node is stamped with ``round_no``; a node still cold keeps its
    original stamp (it is never refreshed); a stamped node that is no longer cold
    loses its stamp.
    """
    return {node_id: previous.get(node_id, round_no) for node_id in cold}


def eligible(
    cold: Iterable[int],
    cold_since: Mapping[int, int],
    round_no: int,
    r: int = DEFAULT_R,
) -> frozenset[int]:
    """Ids that are structurally cold now and have been continuously cold for at
    least ``r`` rounds (``round_no - stamp >= r``). Unstamped nodes are not eligible."""
    return frozenset(
        node_id
        for node_id in cold
        if (stamp := cold_since.get(node_id)) is not None and round_no - stamp >= r
    )
