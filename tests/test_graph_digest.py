"""Tests for the exploration-graph context digest (ADR-0015 / G3)."""

from ares.red.graph.digest import build_digest
from ares.red.graph.store import Store
from ares.red.graph.types import AssetType, EdgeRelation, NodeKind


def test_digest_includes_goal_and_verified_facts(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="prove IDOR on /documents")
        store.record_fact("r1", confidence="observed", evidence="GET /doc/2 leaked bob's doc")
        store.record_fact("r1", confidence="inferred", evidence="maybe injectable")

        digest = build_digest(store, "r1")
        assert "prove IDOR on /documents" in digest
        assert "GET /doc/2 leaked bob's doc" in digest
        # An inferred fact is speculation, not part of the verified evidence chain.
        assert "maybe injectable" not in digest


def test_digest_omits_dismissed_fact(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        fact = store.record_fact("r1", confidence="observed", evidence="transient observation")
        store.set_state(fact, "dismissed")  # retracted

        digest = build_digest(store, "r1")
        assert "transient observation" not in digest


def test_digest_lists_open_intents_and_active_hints(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        fact = store.record_fact("r1", confidence="observed", evidence="endpoint found")
        intent = store.add_node("r1", NodeKind.INTENT, state="open", label="try IDOR on /doc/3")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        store.add_node("r1", NodeKind.HINT, state="active", label="ids look sequential")

        digest = build_digest(store, "r1")
        assert "try IDOR on /doc/3" in digest
        assert "ids look sequential" in digest


def test_digest_respects_fact_cap(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        for n in range(20):
            store.record_fact("r1", confidence="observed", evidence=f"fact number {n}")

        digest = build_digest(store, "r1")
        assert "omitted" in digest
        assert "fact number 19" in digest  # newest kept
        assert "fact number 0" not in digest  # oldest dropped


def test_digest_handles_empty_run(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        digest = build_digest(store, "empty")
        assert "GOAL:" in digest
        assert "none observed yet" in digest


def test_digest_reports_surface_coverage(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        a = store.upsert_asset(AssetType.ENDPOINT, {"url": "http://h/a", "method": "GET"}, "r1")
        store.upsert_asset(AssetType.ENDPOINT, {"url": "http://h/b", "method": "GET"}, "r1")
        fact = store.record_fact("r1", confidence="observed", evidence="hit a")
        store.add_anchor(fact, a)

        digest = build_digest(store, "r1")
        assert "SURFACE COVERAGE" in digest
        assert "1/2 endpoints reached" in digest
        assert "effect-verified" in digest
        assert "floor, not a goal" in digest  # framed as progress, not an objective


def test_digest_coverage_safe_when_no_assets(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        digest = build_digest(store, "r1")
        assert "no assets discovered yet" in digest


def test_digest_retains_an_early_fact_beyond_the_recent_window(tmp_path) -> None:
    # Gap 4: the digest draws from the graph, so an important early observation stays available to
    # the model after it would have scrolled out of the bounded recent-message tail (hybrid memory).
    with Store(tmp_path / "g.db") as store:
        store.add_node("r1", NodeKind.GOAL, state="open", label="goal")
        store.record_fact("r1", confidence="observed", evidence="IMPORTANT admin at /api/admin")
        for n in range(9):  # later facts; the important one is older than any 8-message tail
            store.record_fact("r1", confidence="observed", evidence=f"routine probe {n}")

        digest = build_digest(store, "r1")
        assert "IMPORTANT admin at /api/admin" in digest
