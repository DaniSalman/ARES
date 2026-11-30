"""Tests for Store.coverage — tiered contact-evidence coverage (ADR-0018).

mentioned = discovered; reached = a fact OR confirmed-finding anchor; effect_verified = a
confirmed-finding anchor. Tier 3 (effect_verified) is exercised end-to-end in
test_contact_evidence_audit.py (it needs the recorder + confirmer).
"""

from ares.red.graph.store import Store
from ares.red.graph.types import AssetType, NodeKind


def _endpoint(store: Store, path: str, task: str) -> int:
    return store.upsert_asset(
        AssetType.ENDPOINT, {"url": f"http://h{path}", "method": "GET"}, task
    )


def test_coverage_counts_reached_over_mentioned(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        a1 = _endpoint(store, "/a", "r1")
        a2 = _endpoint(store, "/b", "r1")
        store.upsert_asset(AssetType.SERVICE, {"url": "http://h"}, "r1")  # mentioned, not reached
        f1 = store.record_fact("r1", confidence="observed", evidence="hit a")
        f2 = store.record_fact("r1", confidence="observed", evidence="hit b")
        store.add_anchor(f1, a1)
        store.add_anchor(f2, a2)

        cov = store.coverage("r1")
        assert cov["mentioned"] == 3
        assert cov["reached"] == 2
        assert cov["effect_verified"] == 0
        assert cov["by_type"]["endpoint"] == {"mentioned": 2, "reached": 2, "effect_verified": 0}
        assert cov["by_type"]["service"] == {"mentioned": 1, "reached": 0, "effect_verified": 0}


def test_coverage_empty_run_is_safe(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        assert store.coverage("nobody") == {
            "mentioned": 0,
            "reached": 0,
            "effect_verified": 0,
            "by_type": {},
        }


def test_coverage_is_scoped_to_the_task(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        a = _endpoint(store, "/a", "r1")
        _endpoint(store, "/b", "r2")  # a different run's asset
        f = store.record_fact("r1", confidence="observed", evidence="x")
        store.add_anchor(f, a)

        cov = store.coverage("r1")
        assert cov["mentioned"] == 1
        assert cov["reached"] == 1


def test_coverage_does_not_count_another_runs_fact(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        shared_r1 = _endpoint(store, "/shared", "r1")
        shared_r2 = _endpoint(store, "/shared", "r2")  # same endpoint, idempotent upsert
        assert shared_r1 == shared_r2  # one physical asset, shared across runs
        fact = store.record_fact("r1", confidence="observed", evidence="r1 hit it")
        store.add_anchor(fact, shared_r1)

        assert store.coverage("r1") == {
            "mentioned": 1,
            "reached": 1,
            "effect_verified": 0,
            "by_type": {"endpoint": {"mentioned": 1, "reached": 1, "effect_verified": 0}},
        }
        # r2 discovered the same asset but reached nothing of its own.
        assert store.coverage("r2") == {
            "mentioned": 1,
            "reached": 0,
            "effect_verified": 0,
            "by_type": {"endpoint": {"mentioned": 1, "reached": 0, "effect_verified": 0}},
        }


def test_only_fact_or_confirmed_finding_anchors_count_as_reached(tmp_path) -> None:
    # An anchor from a plain intent is not evidence of contact.
    with Store(tmp_path / "g.db") as store:
        a = _endpoint(store, "/a", "r1")
        intent = store.add_node("r1", NodeKind.INTENT, state="open", label="probe")
        store.add_anchor(intent, a)

        cov = store.coverage("r1")
        assert cov["mentioned"] == 1
        assert cov["reached"] == 0
