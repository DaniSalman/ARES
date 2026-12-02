"""v2 graph schema, migration and intent lifecycle (openspec ``add-v2-planner-engine`` 1.x)."""

from __future__ import annotations

import sqlite3

import pytest

from ares.red.graph import IllegalEdge, Store, validate_edge
from ares.red.graph.types import EdgeRelation, NodeKind
from ares.red.planner.grouping import Block
from ares.red.planner.store_v2 import IntentRefused, V2Graph

_V1_NODES = """
CREATE TABLE exploration_nodes (
    id INTEGER PRIMARY KEY, task_id TEXT NOT NULL, kind TEXT NOT NULL, state TEXT,
    label TEXT, confidence TEXT, evidence TEXT, verdict TEXT, payload TEXT);
INSERT INTO exploration_nodes (task_id, kind, state, label) VALUES ('old', 'goal', 'open', 'g');
"""


def _graph(store: Store, task: str = "r1") -> tuple[V2Graph, int]:
    g = V2Graph(store, task)
    origin = store.add_node(task, NodeKind.FACT, state="origin", label="authorized target")
    return g, origin


def test_old_db_migrates_in_place_idempotently(tmp_path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(_V1_NODES)
    for _ in range(2):  # opening twice must not fail
        with Store(path) as store:
            row = store.get_node(1)
            assert row["content_version"] == 0 and row["cold_since_round"] is None
            assert V2Graph(store, "old").round_no() == 0


def test_covers_edge_rules() -> None:
    assert validate_edge("covers", NodeKind.SUMMARY, NodeKind.FACT) is EdgeRelation.COVERS
    assert validate_edge("covers", NodeKind.SUMMARY, NodeKind.INTENT) is EdgeRelation.COVERS
    with pytest.raises(IllegalEdge):
        validate_edge("covers", NodeKind.FACT, NodeKind.FACT)
    with pytest.raises(IllegalEdge):
        validate_edge("covers", NodeKind.SUMMARY, NodeKind.FINDING)


def test_state_change_bumps_content_version() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        before = g.content_versions()[i]
        assert g.claim(i)
        g.settle(i, "done")
        assert g.content_versions()[i] == before + 2


def test_grounded_intent_created_with_derived_from_edge() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("check document access", [origin], priority=8)
        row = g.node(i)
        assert row["state"] == "open" and g.priority(row) == 8
        assert g.parents(i, "derived_from") == [origin]


def test_multi_parent_intent() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        a = g.add_intent("a", [origin])
        g.claim(a)
        fa = g.record_fact(a, summary="fa", evidence="seen a", confidence="observed")
        g.settle(a, "done")
        i = g.add_intent("combine", [origin, fa])
        assert g.parents(i, "derived_from") == sorted([origin, fa])


@pytest.mark.parametrize("case", ["inferred", "summary", "none", "other_run", "intent"])
def test_ungrounded_intent_refused_without_writes(case: str) -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        a = g.add_intent("a", [origin])
        g.claim(a)
        inferred = g.record_fact(a, summary="maybe", evidence="guess", confidence="inferred")
        other = store.add_node("r2", NodeKind.FACT, state="origin", label="other run")
        sid = g.create_summary(Block((inferred,), ()), "summary", "sig")
        parents = {"inferred": [inferred], "summary": [sid], "none": [],
                   "other_run": [other], "intent": [a]}[case]  # fmt: skip
        before = len(g.rows())
        with pytest.raises(IntentRefused):
            g.add_intent("x", parents)
        assert len(g.rows()) == before


def test_claim_succeeds_once() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        assert g.claim(i) is True
        assert g.claim(i) is False
        assert g.node(i)["state"] == "running"


@pytest.mark.parametrize("state", ["done", "blocked", "exhausted", "stopped"])
def test_terminal_states(state: str) -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        g.claim(i)
        g.settle(i, state)
        assert g.node(i)["state"] == state


def test_next_open_intent_by_priority_then_age() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        low = g.add_intent("low", [origin], priority=2)
        hi1 = g.add_intent("hi1", [origin], priority=9)
        g.add_intent("hi2", [origin], priority=9)
        assert g.next_open_intent()["id"] == hi1
        g.claim(hi1)
        g.settle(hi1, "done")
        assert g.next_open_intent()["id"] != low


def test_action_records_sequence_per_intent() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        for n in range(3):
            g.record_action(i, "http_request", f"GET /x{n} Authorization: Bearer tok_alice", "ok")
        recs = g.actions(i)
        assert [r.seq for r in recs] == [1, 2, 3]
        assert all("tok_alice" not in r.summary for r in recs)


def test_round_counter_and_stamps() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        assert g.next_round() == 1 and g.next_round() == 2
        g.write_stamps({origin: 2})
        assert g.cold_stamps() == {origin: 2}
        g.write_stamps({})
        assert g.cold_stamps() == {}


def test_summary_create_and_supersede_keep_members() -> None:
    with Store(":memory:") as store:
        g, origin = _graph(store)
        i = g.add_intent("probe", [origin])
        g.claim(i)
        f = g.record_fact(i, summary="s", evidence="observed thing", confidence="observed")
        g.settle(i, "done")
        before = {k: dict(v) for k, v in g.rows().items()}
        sid = g.create_summary(Block((i, f), (origin,)), "branch summary", "sig1")
        assert g.members(sid) == [i, f] and g.covered_ids() == {i, f}
        g.supersede([sid])
        assert g.node(sid)["state"] == "superseded"
        assert g.members(sid) == [] and g.covered_ids() == set()
        after = g.rows()
        for nid in (origin, i, f):  # members untouched
            assert after[nid]["evidence"] == before[nid]["evidence"]
            assert after[nid]["state"] == before[nid]["state"]
        assert g.parents(f, "produces") == [i]
