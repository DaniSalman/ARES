"""Tests that knowledge survives closing and reopening the store on the same path."""

from ares.red.graph.store import Store
from ares.red.graph.types import AssetType, NodeKind


def test_assets_and_facts_survive_a_restart(tmp_path) -> None:
    db = tmp_path / "graph.db"

    # First process: write assets (one deduped across two runs) and a fact.
    store = Store(db)
    endpoint_id = store.upsert_asset(
        AssetType.ENDPOINT,
        {"url": "https://app.lab.test/api/x", "method": "GET", "params": ["id"]},
        task_id="r1",
    )
    store.upsert_asset(
        AssetType.ENDPOINT,
        {"url": "https://app.lab.test/api/x", "method": "GET"},
        task_id="r2",
    )
    fact_id = store.record_fact(
        "r1", confidence="inferred", evidence="param id is not injectable"
    )
    store.close()

    # Second process: reopen the same file and read everything back.
    reopened = Store(db)
    try:
        asset = reopened.get_asset(endpoint_id)
        assert asset is not None
        assert asset["attributes"]["params"] == ["id"]  # merged attrs persisted
        assert reopened.asset_task_ids(endpoint_id) == ["r1", "r2"]  # dedup held

        fact = reopened.get_node(fact_id)
        assert fact is not None
        assert fact["kind"] == NodeKind.FACT.value
        assert fact["confidence"] == "inferred"
        assert fact["evidence"] == "param id is not injectable"
    finally:
        reopened.close()
