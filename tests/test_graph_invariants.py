"""Store invariants closed in response to the QA review (red-graph-wiring-qa).

Covers: direct-running intent bypass (#2b), dismissed facts no longer ground (#5b), cyclic
lineage rejection (#5a), and atomic fact+producer recording (#6).
"""

import sqlite3

import pytest

from ares.red.graph.lineage import IllegalEdge
from ares.red.graph.store import Store, UngroundedIntent
from ares.red.graph.types import EdgeRelation, NodeKind


def _facts(store: Store, task: str) -> int:
    return store._conn.execute(
        "SELECT COUNT(*) FROM exploration_nodes WHERE kind = 'fact' AND task_id = ?", (task,)
    ).fetchone()[0]


def test_intent_cannot_be_created_directly_running(tmp_path) -> None:
    # #2b: minting an intent straight into 'running' would skip the grounding gate.
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(UngroundedIntent):
            store.add_node("r1", NodeKind.INTENT, state="running")


def test_dismissed_fact_does_not_ground_an_intent(tmp_path) -> None:
    # #5b: a dismissed fact is gone from the digest, so it must not authorize execution either.
    with Store(tmp_path / "g.db") as store:
        fact = store.record_fact("r1", confidence="observed", evidence="seen")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        assert store.is_grounded(intent) is True

        store.set_state(fact, "dismissed")
        assert store.is_grounded(intent) is False
        with pytest.raises(UngroundedIntent):
            store.set_state(intent, "running")


def test_cycle_closing_edge_is_rejected(tmp_path) -> None:
    # #5a: a fact cannot justify the intent that produced it (that would close a cycle).
    with Store(tmp_path / "g.db") as store:
        origin = store.add_node("r1", NodeKind.FACT, state="origin", label="seed")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, origin, intent)
        store.set_state(intent, "running")
        produced = store.record_fact(
            "r1", confidence="observed", evidence="produced", produced_by=intent
        )
        # intent --produces--> produced already exists; produced --derived_from--> intent cycles.
        with pytest.raises(IllegalEdge):
            store.add_edge(EdgeRelation.DERIVED_FROM, produced, intent)


def test_rejected_producer_leaves_no_orphan_fact(tmp_path) -> None:
    # #6: an invalid produced_by must not leave a committed, unlinked fact behind.
    with Store(tmp_path / "g.db") as store:
        not_an_intent = store.record_fact("r1", confidence="observed", evidence="a fact")
        before = _facts(store, "r1")
        with pytest.raises(IllegalEdge):
            store.record_fact(
                "r1", confidence="observed", evidence="x", produced_by=not_an_intent
            )
        assert _facts(store, "r1") == before  # no orphan fact was committed


def test_edge_write_failure_rolls_back_fact_and_allows_retry(tmp_path) -> None:
    path = tmp_path / "g.db"
    with Store(path) as store:
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store._conn.execute(
            "CREATE TEMP TRIGGER reject_produces BEFORE INSERT ON exploration_edges "
            "WHEN NEW.relation = 'produces' BEGIN SELECT RAISE(ABORT, 'fixture'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="fixture"):
            store.record_fact("r1", confidence="observed", evidence="synthetic", produced_by=intent)

    with Store(path) as store:
        assert _facts(store, "r1") == 0
        assert store.neighbors(intent, EdgeRelation.PRODUCES, direction="out") == []
        fact = store.record_fact(
            "r1", confidence="observed", evidence="synthetic", produced_by=intent
        )
        assert _facts(store, "r1") == 1
        produced = store.neighbors(intent, EdgeRelation.PRODUCES, direction="out")
        assert [n["id"] for n in produced] == [fact]
