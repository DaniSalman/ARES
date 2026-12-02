"""Grouping eligible cold nodes into summary blocks, plus signature and reconcile.

Spec: ``openspec/changes/add-v2-cold-grouping/specs/red-graph-memory/spec.md``.

Rules follow ARTEX as read at ``BaaRai/ARTEX@e38f58d`` (``agent/coldgraph.go`` grouping,
anchors and signature; ``agent/compaction.go`` reconcile), identical at the fork point
([BaaRai@pin] / [both-pins]). Independent Python implementation; pure, no I/O.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ares.red.planner.hotcold import COVERS, Edge, Node

__all__ = ["DEFAULT_K", "SUMMARY_KIND", "Block", "group", "reconcile", "signature"]

#: Minimum block size; singletons are never folded.
DEFAULT_K = 2

#: Node kind of a persisted summary (never an anchor, never joins siblings).
SUMMARY_KIND = "summary"


@dataclass(frozen=True, slots=True)
class Block:
    """A set of nodes to fold into one summary. ``anchors`` are external parents given
    to the summarizer as context; they are never members."""

    members: tuple[int, ...]
    anchors: tuple[int, ...]


class _DisjointSet:
    def __init__(self, ids: Iterable[int]) -> None:
        self._parent = {i: i for i in ids}

    def find(self, x: int) -> int:
        root = x
        while self._parent[root] != root:
            root = self._parent[root]
        while self._parent[x] != root:  # path compression
            self._parent[x], x = root, self._parent[x]
        return root

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self._parent[max(ra, rb)] = min(ra, rb)

    def components(self) -> list[list[int]]:
        out: dict[int, list[int]] = {}
        for i in self._parent:
            out.setdefault(self.find(i), []).append(i)
        return [sorted(ids) for ids in out.values()]


def group(
    eligible: Iterable[int],
    nodes: Iterable[Node],
    edges: Iterable[Edge],
    k: int = DEFAULT_K,
) -> list[Block]:
    """Partition ``eligible`` into blocks of at least ``k`` members (see module docstring)."""
    by_id = {n.id: n for n in nodes}
    members = {i for i in eligible if i in by_id}
    parents_of: dict[int, set[int]] = {}
    ds = _DisjointSet(members)
    for edge in edges:
        if edge.relation == COVERS or edge.parent_id not in by_id or edge.child_id not in by_id:
            continue
        parents_of.setdefault(edge.child_id, set()).add(edge.parent_id)
        if edge.parent_id in members and edge.child_id in members:
            ds.union(edge.parent_id, edge.child_id)  # rule 1: connectivity

    def is_summary(node_id: int) -> bool:
        return by_id[node_id].kind == SUMMARY_KIND

    # rule 2: leftover singletons that share a (non-summary) direct parent
    siblings: dict[int, list[int]] = {}
    for comp in ds.components():
        if len(comp) != 1:
            continue
        for parent in parents_of.get(comp[0], ()):
            if not is_summary(parent):
                siblings.setdefault(parent, []).append(comp[0])
    for sibs in siblings.values():
        for other in sibs[1:]:
            ds.union(sibs[0], other)

    blocks: list[Block] = []
    for comp in ds.components():
        if len(comp) < k:
            continue
        inside = set(comp)
        anchors = {
            p
            for m in comp
            for p in parents_of.get(m, ())
            if p not in inside and not is_summary(p)
        }
        blocks.append(Block(tuple(comp), tuple(sorted(anchors))))
    blocks.sort(key=lambda b: b.members[0])
    return blocks


def signature(block: Block, versions: Mapping[int, int]) -> str:
    """Order-independent change-detection key over member and anchor ids and their
    content versions (a missing version counts as 0)."""
    h = hashlib.sha256()
    for prefix, ids in (("m", block.members), ("a", block.anchors)):
        for node_id in sorted(ids):
            h.update(f"{prefix}:{node_id}:{versions.get(node_id, 0)};".encode())
    return h.hexdigest()


def reconcile(
    blocks: Iterable[Block],
    versions: Mapping[int, int],
    active: Mapping[int, str],
) -> tuple[dict[int, Block], list[Block], list[int]]:
    """Plan summary maintenance. ``active`` maps summary id -> signature.

    Returns ``(reuse, create, supersede)``: ``reuse`` maps an active summary id to the
    unchanged block it still matches; ``create`` lists new or changed blocks;
    ``supersede`` lists active summary ids that match no desired block. Every active
    summary lands in exactly one of ``reuse`` or ``supersede``.
    """
    by_sig: dict[str, int] = {}
    for summary_id in sorted(active):
        by_sig.setdefault(active[summary_id], summary_id)  # first by id wins a duplicate
    reuse: dict[int, Block] = {}
    create: list[Block] = []
    for block in blocks:
        summary_id = by_sig.get(signature(block, versions))
        if summary_id is None or summary_id in reuse:
            create.append(block)
        else:
            reuse[summary_id] = block
    supersede = sorted(s for s in active if s not in reuse)
    return reuse, create, supersede
