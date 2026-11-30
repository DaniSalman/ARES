"""Tests for exploration-node persistence, state/edge legality, and anchors."""

import pytest

from ares.red.graph.lineage import IllegalEdge
from ares.red.graph.states import IllegalTransition
from ares.red.graph.store import Store
from ares.red.graph.types import AssetType, EdgeRelation, NodeKind


def test_nodes_persist_by_kind(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        goal = store.add_node("r1", NodeKind.GOAL, state="open", label="prove IDOR")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        fact = store.add_node("r1", NodeKind.FACT, label="param id reflects")

        assert store.get_node(goal)["kind"] == "goal"
        assert store.get_node(intent)["kind"] == "intent"
        assert [n["id"] for n in store.nodes_by_kind("r1", NodeKind.FACT)] == [fact]


def _grounded_intent(store: Store, run: str = "r1") -> int:
    """An intent grounded in an observed fact, so it may be authorized to run (G2)."""
    fact = store.record_fact(run, confidence="observed", evidence="GET /doc/2 leaked")
    intent = store.add_node(run, NodeKind.INTENT, state="open")
    store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
    return intent


def test_illegal_state_change_is_rejected(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        intent = _grounded_intent(store)
        store.set_state(intent, "running")
        store.set_state(intent, "done")  # terminal
        with pytest.raises(IllegalTransition):
            store.set_state(intent, "running")  # cannot leave a terminal state
        assert store.get_node(intent)["state"] == "done"  # unchanged


def test_legal_state_change_is_applied(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        intent = _grounded_intent(store)
        assert store.set_state(intent, "running") == "running"
        assert store.get_node(intent)["state"] == "running"


def test_illegal_edge_is_rejected(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        parent = store.add_node("r1", NodeKind.INTENT, state="open")
        child = store.add_node("r1", NodeKind.INTENT, state="open")
        # intent derived_from intent -> parent must be fact/finding.
        with pytest.raises(IllegalEdge):
            store.add_edge(EdgeRelation.DERIVED_FROM, parent, child)


def test_legal_edge_is_stored(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.add_node("r1", NodeKind.FACT, label="evidence")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        edge_id = store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        assert edge_id > 0


def test_anchored_fact_is_returned_for_its_asset(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        asset = store.upsert_asset(
            AssetType.SERVICE, {"url": "https://svc.lab.test"}, task_id="r1"
        )
        fact = store.add_node("r1", NodeKind.FACT, label="service exposes /admin")
        store.add_anchor(fact, asset)

        anchored = store.nodes_for_asset(asset)
        assert [n["id"] for n in anchored] == [fact]
        assert anchored[0]["kind"] == "fact"


def test_anchor_requires_the_asset_to_be_registered_in_the_nodes_run(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        attrs = {"url": "https://fixture.invalid"}
        asset = store.upsert_asset(AssetType.SERVICE, attrs, task_id="r1")
        fact = store.record_fact("r2", confidence="observed", evidence="fixture")

        with pytest.raises(IllegalEdge, match="not registered"):
            store.add_anchor(fact, asset)
        assert store.nodes_for_asset(asset) == []

        # A legacy anchor with no matching run membership is still excluded from reads.
        with store._conn:
            store._conn.execute(
                "INSERT INTO exploration_anchors (node_id, asset_id) VALUES (?, ?)",
                (fact, asset),
            )
        assert store.nodes_for_asset(asset) == []


def test_edge_rejects_self_loop(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.add_node("r1", NodeKind.FACT, state="active")
        with pytest.raises(IllegalEdge):
            store.add_edge(EdgeRelation.DERIVED_FROM, fact, fact)


def test_edge_rejects_cross_run_endpoints(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.add_node("r1", NodeKind.FACT, state="active")
        intent = store.add_node("r2", NodeKind.INTENT, state="open")  # different run
        with pytest.raises(IllegalEdge):
            store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)


def test_duplicate_edge_is_idempotent(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.add_node("r1", NodeKind.FACT, state="active")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        e1 = store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        e2 = store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)  # same triple
        assert e1 == e2
        count = store._conn.execute("SELECT COUNT(*) FROM exploration_edges").fetchone()[0]
        assert count == 1


def test_record_fact_links_producing_intent(tmp_path) -> None:
    # G1 back edge: a verified intent produces a new fact; the fact is reachable
    # from the intent along `produces`.
    with Store(tmp_path / "g.db") as store:
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        fact = store.record_fact(
            "r1", confidence="observed", evidence="GET /doc/2 leaked", produced_by=intent
        )
        produced = store.neighbors(intent, EdgeRelation.PRODUCES, direction="out")
        assert [n["id"] for n in produced] == [fact]
        assert produced[0]["kind"] == "fact"


def test_record_fact_produced_by_non_intent_is_rejected(tmp_path) -> None:
    # produced_by must be an intent: a fact cannot produce a fact.
    with Store(tmp_path / "g.db") as store:
        parent_fact = store.add_node("r1", NodeKind.FACT, state="active")
        with pytest.raises(IllegalEdge):
            store.record_fact(
                "r1", confidence="observed", evidence="x", produced_by=parent_fact
            )
