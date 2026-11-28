"""Tests that the store creates the expected SQLite schema and closes cleanly."""

import sqlite3

from ares.red.graph.store import Store


def _names(conn: sqlite3.Connection, kind: str) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = ?", (kind,)
    ).fetchall()
    return {r[0] for r in rows}


def test_tables_exist(tmp_path) -> None:
    store = Store(tmp_path / "graph.db")
    conn = sqlite3.connect(tmp_path / "graph.db")
    try:
        tables = _names(conn, "table")
        assert {
            "assets",
            "asset_tasks",
            "exploration_nodes",
            "exploration_edges",
            "exploration_anchors",
        } <= tables
    finally:
        conn.close()
        store.close()


def test_partial_unique_indexes_exist(tmp_path) -> None:
    store = Store(tmp_path / "graph.db")
    conn = sqlite3.connect(tmp_path / "graph.db")
    try:
        indexes = _names(conn, "index")
        assert {
            "ux_assets_root_domain",
            "ux_assets_ip",
            "ux_assets_subdomain",
            "ux_assets_app",
            "ux_assets_service",
            "ux_assets_endpoint",
        } <= indexes
    finally:
        conn.close()
        store.close()


def test_opens_as_context_manager(tmp_path) -> None:
    with Store(tmp_path / "graph.db") as store:
        assert store.get_asset(999) is None  # empty store, no such asset


def test_reopen_same_path_is_idempotent(tmp_path) -> None:
    # Re-running the schema on an existing file must not error (IF NOT EXISTS).
    Store(tmp_path / "graph.db").close()
    Store(tmp_path / "graph.db").close()
