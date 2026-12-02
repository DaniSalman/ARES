"""Tests for the v2 structural hot/cold classification (openspec change
``add-v2-hotcold-core``, capability ``red-graph-memory``).

Each test names the spec requirement/scenario or roadmap test (MT-n) it covers.
All graphs are small fixtures; rounds come from an explicit counter.
"""

from __future__ import annotations

import ast
import random
from pathlib import Path

import pytest

from ares.red.planner import hotcold
from ares.red.planner.hotcold import (
    DEFAULT_R,
    Edge,
    Node,
    advance_cold_since,
    eligible,
    hot_set,
    is_live_intent,
    structural_cold,
)

LINEAGE_RELATIONS = ("derived_from", "produces", "yields", "proves", "spawns")
SETTLED_INTENT_STATES = ("done", "blocked", "exhausted", "stopped", "deleted")


def intent(node_id: int, state: str = "done") -> Node:
    return Node(node_id, "intent", state)


def fact(node_id: int, state: str = "active") -> Node:
    return Node(node_id, "fact", state)


def e(relation: str, parent: int, child: int) -> Edge:
    return Edge(relation, parent, child)


def classify(nodes: list[Node], edges: list[Edge]) -> tuple[frozenset[int], frozenset[int]]:
    hot = hot_set(nodes, edges)
    return hot, structural_cold(nodes, hot)


class Run:
    """A tiny driver that replays the per-round bookkeeping a planner would do."""

    def __init__(self, nodes: list[Node], edges: list[Edge], r: int = DEFAULT_R) -> None:
        self.nodes = {n.id: n for n in nodes}
        self.edges = list(edges)
        self.r = r
        self.stamps: dict[int, int] = {}

    def set_state(self, node_id: int, state: str) -> None:
        old = self.nodes[node_id]
        self.nodes[node_id] = Node(old.id, old.kind, state)

    def add(self, node: Node, *edges: Edge) -> None:
        self.nodes[node.id] = node
        self.edges.extend(edges)

    def step(self, round_no: int) -> frozenset[int]:
        nodes = list(self.nodes.values())
        _, cold = classify(nodes, self.edges)
        self.stamps = advance_cold_since(cold, self.stamps, round_no)
        return eligible(cold, self.stamps, round_no, self.r)


# --- Requirement: Live intents ------------------------------------------------


@pytest.mark.parametrize("state", ["open", "running", "paused"])
def test_live_intent_states_are_live_and_hot(state: str) -> None:
    node = intent(1, state)
    assert is_live_intent(node)
    assert hot_set([node], []) == {1}


@pytest.mark.parametrize("state", SETTLED_INTENT_STATES)
def test_settled_intent_is_not_live_and_is_cold(state: str) -> None:
    node = intent(1, state)
    assert not is_live_intent(node)
    hot, cold = classify([node], [])
    assert hot == frozenset()
    assert cold == {1}


def test_only_intents_can_be_live() -> None:
    assert not is_live_intent(Node(1, "fact", "open"))
    assert not is_live_intent(Node(2, "finding", "running"))


# --- Requirement: Hot set by ancestry -----------------------------------------


def test_supporting_chain_of_live_intent_stays_hot() -> None:
    # F1 -derived_from-> I0 (done) -produces-> F2 -derived_from-> I1 (running)
    nodes = [fact(1), intent(10, "done"), fact(2), intent(11, "running")]
    edges = [e("derived_from", 1, 10), e("produces", 10, 2), e("derived_from", 2, 11)]
    hot, cold = classify(nodes, edges)
    assert hot == {1, 10, 2, 11}
    assert cold == frozenset()


@pytest.mark.parametrize("relation", LINEAGE_RELATIONS)
def test_every_non_covers_relation_carries_heat(relation: str) -> None:
    nodes = [fact(1), intent(2, "open")]
    assert hot_set(nodes, [e(relation, 1, 2)]) == {1, 2}


def test_covers_edge_never_carries_heat() -> None:
    # X's only path to the live intent is a covers edge; S covers a hot fact.
    nodes = [fact(1), intent(2, "running"), fact(3), Node(4, "summary")]
    edges = [e("derived_from", 1, 2), e("covers", 3, 2), e("covers", 4, 1)]
    hot, cold = classify(nodes, edges)
    assert hot == {1, 2}
    assert cold == {3}  # the summary is not foldable, so never cold


def test_dangling_edges_are_ignored() -> None:
    nodes = [intent(2, "running")]
    assert hot_set(nodes, [e("derived_from", 99, 2), e("produces", 2, 98)]) == {2}


def test_cycle_does_not_hang() -> None:
    nodes = [fact(1), intent(2, "running")]
    edges = [e("derived_from", 1, 2), e("produces", 2, 1)]
    assert hot_set(nodes, edges) == {1, 2}


# --- Requirement: Live intents' direct children stay hot ----------------------


def test_fresh_fact_of_running_intent_is_hot_but_not_deeper_descendants() -> None:
    # L (running) -produces-> F1 -derived_from-> I2 (done) -produces-> F3
    nodes = [intent(1, "running"), fact(2), intent(3, "done"), fact(4)]
    edges = [e("produces", 1, 2), e("derived_from", 2, 3), e("produces", 3, 4)]
    hot, cold = classify(nodes, edges)
    assert hot == {1, 2}
    assert cold == {3, 4}


# --- Requirement: Only intents and facts can be cold --------------------------


@pytest.mark.parametrize("kind", ["finding", "goal", "hint", "begin", "summary"])
def test_non_foldable_kinds_are_never_cold(kind: str) -> None:
    nodes = [Node(1, kind, None), intent(2, "done")]
    edges = [e("yields", 2, 1)] if kind == "finding" else []
    _, cold = classify(nodes, edges)
    assert 1 not in cold
    assert cold == {2}


def test_cold_origin_and_dismissed_facts_are_cold() -> None:
    nodes = [fact(1, "origin"), intent(2, "done"), fact(3, "dismissed")]
    _, cold = classify(nodes, [e("derived_from", 1, 2)])
    assert cold == {1, 2, 3}


def test_origin_is_hot_while_a_live_intent_depends_on_it() -> None:
    nodes = [fact(1, "origin"), intent(2, "running")]
    hot, cold = classify(nodes, [e("derived_from", 1, 2)])
    assert 1 in hot and cold == frozenset()


# --- Requirement: Independent branches stay independent (MT-1 fixture) --------


def _two_branches(a_state: str, b_state: str) -> tuple[list[Node], list[Edge]]:
    """Origin O=1. Branch A: Ia=10 -> Fa=11 -> I1=12 -> F1a=13.
    Branch B: Ib=20 -> Fb=21 -> I2=22 -> F2b=23. Shared only through O."""
    nodes = [
        fact(1, "origin"),
        intent(10), fact(11), intent(12, a_state), fact(13),
        intent(20), fact(21), intent(22, b_state), fact(23),
    ]  # fmt: skip
    edges = [
        e("derived_from", 1, 10), e("produces", 10, 11),
        e("derived_from", 11, 12), e("produces", 12, 13),
        e("derived_from", 1, 20), e("produces", 20, 21),
        e("derived_from", 21, 22), e("produces", 22, 23),
    ]  # fmt: skip
    return nodes, edges


BRANCH_A = {10, 11, 12, 13}
BRANCH_B = {20, 21, 22, 23}


def test_mt1_finished_branch_cold_while_other_branch_continues() -> None:
    hot, cold = classify(*_two_branches(a_state="done", b_state="running"))
    assert hot == {1} | BRANCH_B
    assert cold == BRANCH_A


def test_mt1_each_branch_heats_only_itself_and_shared_origin() -> None:
    hot_a = hot_set(*_two_branches(a_state="running", b_state="done"))
    hot_b = hot_set(*_two_branches(a_state="done", b_state="running"))
    assert hot_a & BRANCH_B == frozenset()
    assert hot_b & BRANCH_A == frozenset()
    assert hot_a & hot_b == {1}  # the only genuinely shared dependency


# --- Requirement: Shared dependencies stay hot while needed (MT-7, hot part) ---


def test_mt7_shared_fact_hot_while_dependent_live_then_cold() -> None:
    nodes = [fact(1), intent(2, "done"), intent(3, "running")]
    edges = [e("derived_from", 1, 2), e("derived_from", 1, 3)]
    hot, cold = classify(nodes, edges)
    assert 1 in hot and cold == {2}
    nodes[2] = intent(3, "done")
    _, cold = classify(nodes, edges)
    assert cold == {1, 2, 3}


# --- Requirement: Cold-since stamp --------------------------------------------


def test_new_cold_node_is_stamped_with_current_round() -> None:
    assert advance_cold_since({5}, {}, 3) == {5: 3}


def test_stamp_not_refreshed_while_cold() -> None:
    assert advance_cold_since({5}, {5: 3}, 7) == {5: 3}


def test_reheating_clears_stamp_and_later_cooling_restamps() -> None:
    stamps = advance_cold_since(set(), {5: 3}, 8)
    assert stamps == {}
    assert advance_cold_since({5}, stamps, 9) == {5: 9}


def test_advance_does_not_mutate_previous() -> None:
    previous = {5: 3, 6: 1}
    advance_cold_since({5}, previous, 7)
    assert previous == {5: 3, 6: 1}


# --- Requirement: Eligibility after R continuous cold rounds ------------------


def test_default_r_is_six() -> None:
    assert DEFAULT_R == 6


def test_eligibility_boundary() -> None:
    assert eligible({5}, {5: 10}, 15) == frozenset()
    assert eligible({5}, {5: 10}, 16) == {5}


def test_stamped_but_not_currently_cold_is_not_eligible() -> None:
    assert eligible(set(), {5: 0}, 100) == frozenset()


def test_unstamped_is_not_eligible() -> None:
    assert eligible({5}, {}, 100) == frozenset()


def test_custom_r() -> None:
    assert eligible({5}, {5: 10}, 12, r=2) == {5}
    assert eligible({5}, {5: 10}, 11, r=2) == frozenset()


def test_mt2_settled_branch_eligible_after_six_rounds_not_five() -> None:
    run = Run([fact(1), intent(2, "running"), fact(3)],
              [e("derived_from", 1, 2), e("produces", 2, 3)])  # fmt: skip
    assert run.step(1) == frozenset()
    run.set_state(2, "done")  # settles during round 3
    for round_no in range(3, 9):  # rounds 3..8 = stamp + 0..5
        assert run.step(round_no) == frozenset(), round_no
    assert run.step(9) == {1, 2, 3}  # stamp 3 + 6


def test_reheated_node_starts_counting_again() -> None:
    r0 = 10
    run = Run([fact(1), intent(2, "done")], [e("derived_from", 1, 2)])
    for round_no in range(r0, r0 + 4):
        assert run.step(round_no) == frozenset()
    run.set_state(2, "running")  # reheat at r0 + 4 (fact 1 is its parent)
    assert run.step(r0 + 4) == frozenset()
    assert run.stamps == {}
    run.set_state(2, "deleted")  # cold again from r0 + 5
    for round_no in range(r0 + 5, r0 + 11):
        assert run.step(round_no) == frozenset(), round_no
    assert run.step(r0 + 11) == {1, 2}


def test_mt12_cold_origin_becomes_eligible() -> None:
    run = Run([fact(1, "origin"), intent(2, "done")], [e("derived_from", 1, 2)])
    for round_no in range(0, 6):
        assert 1 not in run.step(round_no)
    assert 1 in run.step(6)


# --- Requirement: Deterministic and side-effect free --------------------------


def test_repeatable_and_order_independent() -> None:
    nodes, edges = _two_branches(a_state="done", b_state="running")
    first = classify(nodes, edges)
    assert classify(nodes, edges) == first
    rng = random.Random(0)  # noqa: S311 - deterministic shuffle, not crypto
    for _ in range(5):
        n2, e2 = nodes[:], edges[:]
        rng.shuffle(n2)
        rng.shuffle(e2)
        assert classify(n2, e2) == first


def test_module_has_no_storage_model_or_network_imports() -> None:
    tree = ast.parse(Path(hotcold.__file__).read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported <= {"__future__", "collections.abc", "dataclasses"}


# --- Multi-round fixtures (task 2.2) ------------------------------------------


def test_mt3_new_work_on_branch_b_does_not_keep_branch_a_hot() -> None:
    nodes, edges = _two_branches(a_state="done", b_state="running")
    run = Run(nodes, edges)
    latest_b_fact, latest_b_intent = 23, 22
    for round_no in range(1, 9):
        # Each round: settle B's current intent and derive a new live one from B only.
        run.set_state(latest_b_intent, "done")
        new_intent, new_fact = 100 + 2 * round_no, 101 + 2 * round_no
        run.add(intent(new_intent, "running"), e("derived_from", latest_b_fact, new_intent))
        run.add(fact(new_fact), e("produces", new_intent, new_fact))
        latest_b_intent, latest_b_fact = new_intent, new_fact

        ready = run.step(round_no)
        _, cold = classify(list(run.nodes.values()), run.edges)
        assert BRANCH_A <= cold, round_no  # A stays cold throughout
        if round_no < 7:  # stamped at round 1, so eligible from round 7
            assert ready & BRANCH_A == frozenset(), round_no
        else:
            assert BRANCH_A <= ready, round_no


def test_mt7_shared_fact_eligible_r_rounds_after_last_dependent_settles() -> None:
    # Fs=1 supports I1=2 (done) and I2=3 (running until round 4). I1 produces F=4.
    run = Run(
        [fact(1), intent(2, "done"), intent(3, "running"), fact(4)],
        [e("derived_from", 1, 2), e("derived_from", 1, 3), e("produces", 2, 4)],
    )
    for round_no in range(1, 5):
        ready = run.step(round_no)
        assert 1 not in ready
    run.set_state(3, "done")  # settles during round 5
    for round_no in range(5, 11):
        ready = run.step(round_no)
        assert 1 not in ready, round_no
        assert ({2, 4} <= ready) == (round_no >= 7), round_no
    assert 1 in run.step(11)
