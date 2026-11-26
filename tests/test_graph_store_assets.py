"""Tests for idempotent asset upsert, attribute merge, and shared-across-runs."""

import pytest

from ares.red.graph.identity import InvalidAsset
from ares.red.graph.store import Store
from ares.red.graph.types import AssetType


def _count_assets(store: Store) -> int:
    return store._conn.execute("SELECT COUNT(*) FROM assets").fetchone()[0]


def test_same_endpoint_twice_is_one_row(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        a = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "GET"},
            task_id="r1",
        )
        # Re-register from another run, method in different case -> same natural key.
        b = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "get"},
            task_id="r2",
        )
        assert a == b
        assert _count_assets(store) == 1


def test_later_registration_merges_new_params(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        asset_id = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "GET"},
            task_id="r1",
        )
        store.upsert_asset(
            AssetType.ENDPOINT,
            {
                "url": "https://app.lab.test/api/x",
                "method": "GET",
                "params": ["id", "q"],
            },
            task_id="r1",
        )
        asset = store.get_asset(asset_id)
        assert asset is not None
        assert asset["attributes"]["params"] == ["id", "q"]
        assert _count_assets(store) == 1


def test_two_runs_on_one_ip_share_the_row(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        a = store.upsert_asset(AssetType.IP, {"ip": "10.0.0.5"}, task_id="r1")
        b = store.upsert_asset(AssetType.IP, {"ip": "10.0.0.5"}, task_id="r2")
        assert a == b
        assert _count_assets(store) == 1
        assert store.asset_task_ids(a) == ["r1", "r2"]


def test_method_is_normalized_in_storage(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        asset_id = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "post"},
            task_id="r1",
        )
        asset = store.get_asset(asset_id)
        assert asset is not None
        assert asset["method"] == "POST"
        assert asset["attributes"]["method"] == "POST"


def test_invalid_asset_is_not_stored(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(InvalidAsset):
            store.upsert_asset(AssetType.ROOT_DOMAIN, {"domain": "com"}, task_id="r1")
        assert _count_assets(store) == 0


def test_list_attributes_union_on_reupsert(tmp_path) -> None:
    # ARTEX parity: list-valued attrs are UNIONED (dedup), not overwritten.
    with Store(tmp_path / "g.db") as store:
        aid = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "GET", "params": ["id"]},
            task_id="r1",
        )
        store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/x", "method": "GET", "params": ["q", "id"]},
            task_id="r1",
        )
        assert sorted(store.get_asset(aid)["attributes"]["params"]) == ["id", "q"]


def test_scalar_none_does_not_erase(tmp_path) -> None:
    # ARTEX parity: COALESCE semantics — a None in a later upsert keeps the old value.
    with Store(tmp_path / "g.db") as store:
        aid = store.upsert_asset(
            AssetType.SERVICE,
            {"url": "https://app.lab.test", "page_title": "Home"},
            task_id="r1",
        )
        store.upsert_asset(
            AssetType.SERVICE,
            {"url": "https://app.lab.test", "page_title": None},
            task_id="r1",
        )
        assert store.get_asset(aid)["attributes"]["page_title"] == "Home"
