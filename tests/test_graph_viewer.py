"""Offline viewer tests using synthetic SQLite graph records."""

import json
from http.client import HTTPConnection
from threading import Thread

from ares.graph_viewer.server import create_server
from ares.graph_viewer.snapshot import read_snapshot
from ares.red.graph import AssetType, EdgeRelation, NodeKind, Store


def test_missing_graph_waits_without_creating_a_file(tmp_path) -> None:
    path = tmp_path / "run #1.db"
    assert read_snapshot(path) == {"status": "waiting"}
    assert not path.exists()
    with Store(path):
        assert read_snapshot(path)["runs"] == []


def test_snapshot_is_committed_run_local_and_contains_only_display_fields(tmp_path) -> None:
    path = tmp_path / "run #1.db"
    sentinel = "sensitive-fixture-value"
    with Store(path) as store:
        root = store.add_node(sentinel, NodeKind.FACT, state="origin", label=sentinel)
        intent = store.add_node(sentinel, NodeKind.INTENT, state="open", label=sentinel)
        edge = store.add_edge(EdgeRelation.DERIVED_FROM, root, intent)
        asset = store.upsert_asset(
            AssetType.ENDPOINT, {"url": f"https://example.invalid/{sentinel}", "method": "GET"},
            sentinel,
        )
        initial = read_snapshot(path, root)
        assert initial["run"] == root
        assert initial["assets"] == [
            {"id": asset, "type": "endpoint", "tier": "mentioned", "tested": False}
        ]
        assert initial["edges"] == [
            {"id": edge, "relation": "derived_from", "source": root, "target": intent}
        ]

        store.set_state(intent, "running")
        fact = store.record_fact(
            sentinel, confidence="observed", evidence=sentinel, produced_by=intent
        )
        store.add_anchor(fact, asset)
        store.set_state(intent, "done")
        other = store.add_node("other", NodeKind.FACT, state="origin", label=sentinel)
        store.upsert_asset(
            AssetType.ENDPOINT, {"url": f"https://example.invalid/{sentinel}", "method": "GET"},
            "other",
        )

        assert read_snapshot(path)["run"] == other
        assert read_snapshot(path, other)["assets"][0]["tested"] is False
        committed = read_snapshot(path, root)
        assert committed["nodes"][1]["state"] == "done"
        assert committed["assets"][0]["tested"] is True
        assert committed["anchors"] == [{"node": fact, "asset": asset}]
        assert sentinel not in json.dumps(committed)

        store._conn.execute(
            "UPDATE exploration_nodes SET state = 'running' WHERE id = ?", (intent,)
        )
        assert read_snapshot(path, root)["nodes"][1]["state"] == "done"
        store._conn.rollback()


def test_invalid_database_displays_a_generic_status(tmp_path) -> None:
    path = tmp_path / "graph.db"
    path.write_text("Not a database.")
    assert read_snapshot(path) == {"status": "error"}


def test_legacy_finding_state_cannot_overstate_its_verdict(tmp_path) -> None:
    path = tmp_path / "graph.db"
    with Store(path) as store:
        with store._conn:
            store._conn.execute(
                "INSERT INTO exploration_nodes (task_id, kind, state, verdict) "
                "VALUES ('fixture', 'finding', 'confirmed', 'needs_validation')"
            )
        node = read_snapshot(path)["nodes"][0]
        assert node["state"] == node["verdict"] == "needs_validation"


def test_server_is_local_and_has_no_write_or_file_selection_route(tmp_path) -> None:
    path = tmp_path / "selected.db"
    with create_server(path, 0) as server:
        assert server.server_address[0] == "127.0.0.1"
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        try:
            conn.request("GET", "/snapshot")
            response = conn.getresponse()
            assert response.status == 200
            assert json.loads(response.read()) == {"status": "waiting"}

            conn.request("GET", "/snapshot?db=other.db")
            assert conn.getresponse().status == 400
            conn.close()

            conn.request("POST", "/snapshot")
            assert conn.getresponse().status >= 400
            conn.close()

            conn.request("GET", "/snapshot", headers={"Host": "example.invalid"})
            assert conn.getresponse().status == 403
        finally:
            conn.close()
            server.shutdown()
            worker.join()
        assert not path.exists()
