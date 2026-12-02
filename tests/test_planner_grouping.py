"""Tests for cold-node grouping, anchors, signature and reconcile (openspec change
``add-v2-cold-grouping``)."""

from __future__ import annotations

import ast
import random
from pathlib import Path

from ares.red.planner import grouping
from ares.red.planner.grouping import Block, group, reconcile, signature
from ares.red.planner.hotcold import Edge, Node


def n(node_id: int, kind: str = "fact", state: str | None = "active") -> Node:
    return Node(node_id, kind, state)


def e(relation: str, parent: int, child: int) -> Edge:
    return Edge(relation, parent, child)


def test_connected_chain_forms_one_block() -> None:
    nodes = [n(1), n(2, "intent", "done"), n(3)]
    edges = [e("derived_from", 1, 2), e("produces", 2, 3)]
    assert group({1, 2, 3}, nodes, edges) == [Block((1, 2, 3), ())]


def test_non_eligible_node_does_not_join_cold_nodes() -> None:
    # 1 -> 2 (hot, not eligible) -> 3 ; 1 and 3 are not siblings either.
    nodes = [n(1), n(2, "intent", "running"), n(3)]
    edges = [e("derived_from", 1, 2), e("produces", 2, 3)]
    assert group({1, 3}, nodes, edges) == []


def test_flat_dead_leaves_under_hot_hub_are_rescued_with_hub_as_anchor() -> None:
    nodes = [n(10, "intent", "running"), n(1), n(2), n(3)]
    edges = [e("produces", 10, 1), e("produces", 10, 2), e("produces", 10, 3)]
    assert group({1, 2, 3}, nodes, edges) == [Block((1, 2, 3), (10,))]


def test_existing_block_is_not_absorbed_by_rescue() -> None:
    # P has children 1 (singleton) and 2 (in block {2,3}).
    nodes = [n(9, "intent", "running"), n(1), n(2), n(3, "intent", "done")]
    edges = [e("produces", 9, 1), e("produces", 9, 2), e("derived_from", 2, 3)]
    assert group({1, 2, 3}, nodes, edges) == [Block((2, 3), (9,))]


def test_lone_node_is_dropped() -> None:
    assert group({1}, [n(1)], []) == []


def test_summary_parent_is_never_anchor_or_sibling_link() -> None:
    nodes = [n(50, "summary", None), n(1), n(2)]
    edges = [e("derived_from", 50, 1), e("derived_from", 50, 2)]
    assert group({1, 2}, nodes, edges) == []


def test_anchors_are_external_non_summary_parents_only() -> None:
    nodes = [n(7), n(8, "summary", None), n(1, "intent", "done"), n(2)]
    edges = [e("derived_from", 7, 1), e("derived_from", 8, 1), e("produces", 1, 2)]
    assert group({1, 2}, nodes, edges) == [Block((1, 2), (7,))]


def test_covers_edges_never_join() -> None:
    nodes = [n(1), n(2)]
    assert group({1, 2}, nodes, [e("covers", 1, 2)]) == []


def test_custom_k() -> None:
    nodes = [n(1), n(2, "intent", "done")]
    edges = [e("derived_from", 1, 2)]
    assert group({1, 2}, nodes, edges, k=3) == []


def test_order_independent_and_sorted_output() -> None:
    nodes = [n(i) for i in range(1, 8)] + [n(20, "intent", "running")]
    edges = [e("derived_from", 1, 2), e("derived_from", 6, 7),
             e("produces", 20, 4), e("produces", 20, 5)]  # fmt: skip
    first = group({1, 2, 4, 5, 6, 7}, nodes, edges)
    assert first == [Block((1, 2), ()), Block((4, 5), (20,)), Block((6, 7), ())]
    rng = random.Random(1)  # noqa: S311 - deterministic shuffle, not crypto
    for _ in range(5):
        n2, e2 = nodes[:], edges[:]
        rng.shuffle(n2)
        rng.shuffle(e2)
        assert group({7, 6, 5, 4, 2, 1}, n2, e2) == first


def test_module_imports_only_stdlib_and_hotcold() -> None:
    tree = ast.parse(Path(grouping.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported <= {
        "__future__", "collections.abc", "dataclasses", "hashlib", "ares.red.planner.hotcold",
    }


# --- signature ----------------------------------------------------------------

B = Block((12, 28, 41), (50,))
V = {12: 1, 28: 1, 41: 2, 50: 3}


def test_signature_stable_under_reordering() -> None:
    assert signature(B, V) == signature(Block((41, 12, 28), (50,)), dict(reversed(V.items())))


def test_signature_changes_with_member_or_anchor_version() -> None:
    assert signature(B, V) != signature(B, {**V, 28: 2})
    assert signature(B, V) != signature(B, {**V, 50: 4})


def test_signature_changes_with_membership() -> None:
    assert signature(B, V) != signature(Block((12, 28, 41, 60), (50,)), V)
    assert signature(B, V) != signature(Block((12, 28, 41), (50, 51)), V)
    assert signature(B, V) != signature(Block((12, 28), (41, 50)), V)  # member vs anchor


def test_missing_version_counts_as_zero() -> None:
    assert signature(B, {}) == signature(B, {12: 0, 28: 0, 41: 0, 50: 0})


# --- reconcile ----------------------------------------------------------------


def test_unchanged_block_is_reused() -> None:
    reuse, create, supersede = reconcile([B], V, {900: signature(B, V)})
    assert reuse == {900: B} and create == [] and supersede == []


def test_changed_block_supersedes_and_creates() -> None:
    grown = Block((12, 28, 41, 60), (50,))
    reuse, create, supersede = reconcile([grown], V, {900: signature(B, V)})
    assert reuse == {} and create == [grown] and supersede == [900]


def test_duplicate_active_signature_lands_once() -> None:
    sig = signature(B, V)
    reuse, create, supersede = reconcile([B], V, {901: sig, 900: sig})
    assert reuse == {900: B} and create == [] and supersede == [901]
