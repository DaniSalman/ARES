"""Read committed graph records into a small, browser-safe projection."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from ares.red.graph.states import legal_states
from ares.red.graph.types import AssetType, Confidence, EdgeRelation, NodeKind, Verdict


def read_snapshot(path: Path, run_id: int | None = None) -> dict[str, Any]:
    """Read one snapshot through a read-only connection to the selected file."""
    if not path.is_file():
        return {"status": "waiting" if not path.exists() else "error"}

    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=0.15)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.execute("BEGIN")
            return _read_graph(conn, run_id)
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return {"status": "busy"}
        if str(exc).startswith("no such table:") or not path.exists():
            return {"status": "waiting"}
        return {"status": "error"}
    except (sqlite3.DatabaseError, OSError, ValueError, TypeError):
        return {"status": "error"}


def _read_graph(conn: sqlite3.Connection, run_id: int | None) -> dict[str, Any]:
    # The first node ID is the display token. Storage task IDs can contain arbitrary text.
    runs = conn.execute(
        "SELECT MIN(id) AS id, task_id, COUNT(*) AS nodes FROM exploration_nodes "
        "GROUP BY task_id ORDER BY MAX(id) DESC"
    ).fetchall()
    snapshot = {
        "status": "ready",
        "runs": [{"id": int(row["id"]), "nodes": int(row["nodes"])} for row in runs],
        "run": None,
        "nodes": [],
        "assets": [],
        "edges": [],
        "anchors": [],
    }
    if not runs:
        return snapshot

    selected = next((row for row in runs if row["id"] == run_id), runs[0])
    task_id = selected["task_id"]
    nodes = [
        _node(row)
        for row in conn.execute(
            "SELECT id, kind, state, confidence, verdict FROM exploration_nodes "
            "WHERE task_id = ? ORDER BY id",
            (task_id,),
        )
    ]
    assets = [
        {"id": int(row["id"]), "type": AssetType(row["type"]).value}
        for row in conn.execute(
            "SELECT a.id, a.type FROM assets a JOIN asset_tasks t ON t.asset_id = a.id "
            "WHERE t.task_id = ? ORDER BY a.id",
            (task_id,),
        )
    ]
    node_by_id = {node["id"]: node for node in nodes}
    asset_ids = {asset["id"] for asset in assets}
    edges = [
        {
            "id": int(row["id"]),
            "relation": EdgeRelation(row["relation"]).value,
            "source": int(row["parent_id"]),
            "target": int(row["child_id"]),
        }
        for row in conn.execute(
            "SELECT e.id, e.relation, e.parent_id, e.child_id FROM exploration_edges e "
            "JOIN exploration_nodes p ON p.id = e.parent_id "
            "JOIN exploration_nodes c ON c.id = e.child_id "
            "WHERE p.task_id = ? AND c.task_id = ? ORDER BY e.id",
            (task_id, task_id),
        )
    ]
    anchors = [
        {"node": int(row["node_id"]), "asset": int(row["asset_id"])}
        for row in conn.execute(
            "SELECT a.node_id, a.asset_id FROM exploration_anchors a "
            "JOIN exploration_nodes n ON n.id = a.node_id "
            "WHERE n.task_id = ? ORDER BY a.node_id, a.asset_id",
            (task_id,),
        )
        if row["asset_id"] in asset_ids
    ]
    # The evidence tier of each asset (ADR-0018): a fact anchor means the endpoint was reached;
    # a confirmed-finding anchor means its effect was verified (and implies reached).
    reached: set[int] = set()
    verified: set[int] = set()
    for anchor in anchors:
        node = node_by_id.get(anchor["node"])
        if node is None:
            continue
        if node["kind"] == NodeKind.FACT.value:
            reached.add(anchor["asset"])
        elif node["kind"] == NodeKind.FINDING.value and node["verdict"] == Verdict.CONFIRMED.value:
            reached.add(anchor["asset"])
            verified.add(anchor["asset"])
    for asset in assets:
        aid = asset["id"]
        if aid in verified:
            tier = "effect_verified"
        elif aid in reached:
            tier = "reached"
        else:
            tier = "mentioned"
        asset["tier"] = tier
        asset["tested"] = aid in reached  # kept for back-compat with the current UI
    snapshot.update(
        run=int(selected["id"]), nodes=nodes, assets=assets, edges=edges, anchors=anchors
    )
    return snapshot


def _node(row: sqlite3.Row) -> dict[str, Any]:
    kind = NodeKind(row["kind"])
    state = row["state"]
    verdict = None
    if kind is NodeKind.FINDING:
        # Legacy state fields can disagree with the confirmer's recorded verdict.
        verdict = Verdict(row["verdict"]).value if row["verdict"] else None
        state = verdict
    if state is not None and (kind is NodeKind.BEGIN or state not in legal_states(kind)):
        raise ValueError("invalid graph state")
    return {
        "id": int(row["id"]),
        "kind": kind.value,
        "state": state,
        "confidence": Confidence(row["confidence"]).value if row["confidence"] else None,
        "verdict": verdict,
    }
