"""v2 graph operations over the shared SQLite ``Store`` (openspec ``add-v2-planner-engine``).

``V2Graph`` binds one run (``task_id``) and adds the planner/worker lifecycle the v1 store
does not have: grounded planner-created intents, the conditional claim, the round counter
and cold-since stamps, worker action records, and persistent summaries with ``covers``
membership. It writes through the same connection, so v1 invariants (redaction, finding
discipline via ``Store.record_finding``, the grounding gate) keep applying.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ares.findings import Finding
from ares.red.graph.lineage import validate_edge
from ares.red.graph.redaction import redact_graph_text
from ares.red.graph.store import Store
from ares.red.graph.types import Confidence, EdgeRelation, NodeKind, Verdict
from ares.red.planner.grouping import Block
from ares.red.planner.hotcold import Edge, Node

__all__ = ["LIVE_STATES", "TERMINAL_STATES", "IntentRefused", "V2Graph"]

LIVE_STATES = ("open", "running", "paused")
TERMINAL_STATES = ("done", "blocked", "exhausted", "stopped", "deleted")
DEFAULT_PRIORITY = 5


class IntentRefused(ValueError):
    """The planner asked for an intent that is not grounded in verified evidence."""


@dataclass(frozen=True)
class ActionRecord:
    intent_id: int
    seq: int
    tool: str
    summary: str
    status: str


def _one_line(text: str, cap: int = 400) -> str:
    flat = " ".join(redact_graph_text(text or "").split())
    return flat[:cap]


class V2Graph:
    """The v2 view of one run's exploration graph."""

    def __init__(self, store: Store, task_id: str) -> None:
        self.store = store
        self.task_id = task_id
        self._conn = store._conn  # same connection: one writer, v1 invariants intact

    # -- reads ---------------------------------------------------------------

    def rows(self) -> dict[int, dict[str, Any]]:
        cur = self._conn.execute(
            "SELECT * FROM exploration_nodes WHERE task_id = ? ORDER BY id", (self.task_id,)
        )
        return {int(r["id"]): dict(r) for r in cur.fetchall()}

    def node(self, node_id: int) -> dict[str, Any] | None:
        row = self.store.get_node(node_id)
        return row if row is not None and row["task_id"] == self.task_id else None

    def edges(self) -> list[Edge]:
        cur = self._conn.execute(
            "SELECT e.relation, e.parent_id, e.child_id FROM exploration_edges e "
            "JOIN exploration_nodes n ON n.id = e.child_id WHERE n.task_id = ? ORDER BY e.id",
            (self.task_id,),
        )
        return [Edge(r["relation"], int(r["parent_id"]), int(r["child_id"])) for r in cur]

    def snapshot(self) -> tuple[list[Node], list[Edge]]:
        nodes = [Node(i, r["kind"], r["state"]) for i, r in self.rows().items()]
        return nodes, self.edges()

    def parents(self, node_id: int, relation: str | None = None) -> list[int]:
        q = "SELECT parent_id FROM exploration_edges WHERE child_id = ?"
        args: tuple[Any, ...] = (node_id,)
        if relation:
            q += " AND relation = ?"
            args = (node_id, relation)
        return [int(r[0]) for r in self._conn.execute(q + " ORDER BY parent_id", args)]

    def children(self, node_id: int, relation: str | None = None) -> list[int]:
        q = "SELECT child_id FROM exploration_edges WHERE parent_id = ?"
        args: tuple[Any, ...] = (node_id,)
        if relation:
            q += " AND relation = ?"
            args = (node_id, relation)
        return [int(r[0]) for r in self._conn.execute(q + " ORDER BY child_id", args)]

    @staticmethod
    def payload(row: Mapping[str, Any]) -> dict[str, Any]:
        raw = row.get("payload")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def priority(self, row: Mapping[str, Any]) -> int:
        try:
            return int(self.payload(row).get("priority", DEFAULT_PRIORITY))
        except (TypeError, ValueError):
            return DEFAULT_PRIORITY

    # -- grounding -------------------------------------------------------------

    def grounding_problem(self, parent_id: int) -> str | None:
        """Why ``parent_id`` cannot ground an intent, or ``None`` when it can."""
        row = self.node(parent_id)
        if row is None:
            return f"#{parent_id} is not a node of this run"
        kind = row["kind"]
        if kind == NodeKind.FACT.value:
            if row["state"] == "dismissed":
                return f"fact #{parent_id} is dismissed"
            if row["state"] == "origin" or row["confidence"] == Confidence.OBSERVED.value:
                return None
            return f"fact #{parent_id} is inferred, not observed"
        if kind == NodeKind.FINDING.value:
            if row["verdict"] == Verdict.CONFIRMED.value:
                return None
            return f"finding #{parent_id} is not confirmed"
        return f"#{parent_id} is a {kind}; parents must be facts or confirmed findings"

    # -- intents (planner-created only) ----------------------------------------

    def add_intent(
        self, summary: str, parent_ids: Iterable[int], priority: int = DEFAULT_PRIORITY
    ) -> int:
        """Create an ``open`` intent derived from verified parents, atomically.

        Raises :class:`IntentRefused` (nothing written) when there is no parent or any
        parent fails :meth:`grounding_problem`.
        """
        parents = sorted({int(p) for p in parent_ids})
        if not parents:
            raise IntentRefused("an intent needs at least one parent fact or confirmed finding")
        problems = [p for p in (self.grounding_problem(pid) for pid in parents) if p]
        if problems:
            raise IntentRefused("; ".join(problems))
        text = _one_line(summary, 300)
        if not text:
            raise IntentRefused("an intent needs a non-empty summary")
        prio = max(0, min(10, int(priority)))
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO exploration_nodes (task_id, kind, state, label, payload) "
                "VALUES (?, ?, 'open', ?, ?)",
                (self.task_id, NodeKind.INTENT.value, text, json.dumps({"priority": prio})),
            )
            intent_id = int(cur.lastrowid)
            for pid in parents:
                parent_kind = NodeKind(self.node(pid)["kind"])  # type: ignore[index]
                validate_edge(EdgeRelation.DERIVED_FROM, parent_kind, NodeKind.INTENT)
                self._conn.execute(
                    "INSERT INTO exploration_edges (relation, parent_id, child_id) "
                    "VALUES (?, ?, ?)",
                    (EdgeRelation.DERIVED_FROM.value, pid, intent_id),
                )
        return intent_id

    def next_open_intent(self) -> dict[str, Any] | None:
        opens = [
            r
            for r in self.rows().values()
            if r["kind"] == NodeKind.INTENT.value and r["state"] == "open"
        ]
        if not opens:
            return None
        return sorted(opens, key=lambda r: (-self.priority(r), r["id"]))[0]

    def claim(self, intent_id: int) -> bool:
        """Conditional ``open`` -> ``running``; succeeds at most once and only if grounded."""
        if not self.store.is_grounded(intent_id):
            return False
        with self._conn:
            cur = self._conn.execute(
                "UPDATE exploration_nodes SET state = 'running', "
                "content_version = content_version + 1 "
                "WHERE id = ? AND task_id = ? AND kind = 'intent' AND state = 'open'",
                (intent_id, self.task_id),
            )
        return cur.rowcount == 1

    def settle(self, intent_id: int, state: str) -> None:
        """Move a running intent to a terminal state (done/blocked/exhausted/stopped)."""
        if state not in TERMINAL_STATES:
            raise ValueError(f"{state!r} is not a terminal intent state")
        self.store.set_state(intent_id, state)

    def stop_running(self) -> None:
        for row in self.rows().values():
            if row["kind"] == NodeKind.INTENT.value and row["state"] == "running":
                self.store.set_state(int(row["id"]), "stopped")

    # -- facts and findings ------------------------------------------------------

    def record_fact(
        self, intent_id: int, *, summary: str, evidence: str, confidence: str
    ) -> int:
        return self.store.record_fact(
            self.task_id,
            confidence=Confidence(confidence),
            evidence=_one_line(evidence) or "(no evidence)",
            label=_one_line(summary, 300) or None,
            produced_by=intent_id,
        )

    def record_finding(self, finding: Finding, target: Any, intent_id: int) -> int:
        """Store a finding stamped with the verdict the confirmer already returned, and link
        it from the intent that produced it (``yields``)."""
        node_id = self.store.record_finding(
            finding, target, self.task_id, confirm_fn=lambda f, t, **k: finding.verdict
        )
        self.store.add_edge(EdgeRelation.YIELDS, intent_id, node_id)
        return node_id

    # -- rounds and stamps ---------------------------------------------------------

    def next_round(self) -> int:
        with self._conn:
            self._conn.execute(
                "INSERT INTO run_rounds (task_id, round_no) VALUES (?, 1) "
                "ON CONFLICT(task_id) DO UPDATE SET round_no = round_no + 1",
                (self.task_id,),
            )
        return self.round_no()

    def round_no(self) -> int:
        row = self._conn.execute(
            "SELECT round_no FROM run_rounds WHERE task_id = ?", (self.task_id,)
        ).fetchone()
        return int(row[0]) if row else 0

    def cold_stamps(self) -> dict[int, int]:
        cur = self._conn.execute(
            "SELECT id, cold_since_round FROM exploration_nodes "
            "WHERE task_id = ? AND cold_since_round IS NOT NULL",
            (self.task_id,),
        )
        return {int(r[0]): int(r[1]) for r in cur}

    def write_stamps(self, stamps: Mapping[int, int]) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE exploration_nodes SET cold_since_round = NULL WHERE task_id = ?",
                (self.task_id,),
            )
            self._conn.executemany(
                "UPDATE exploration_nodes SET cold_since_round = ? WHERE id = ? AND task_id = ?",
                [(r, i, self.task_id) for i, r in stamps.items()],
            )

    def content_versions(self) -> dict[int, int]:
        cur = self._conn.execute(
            "SELECT id, content_version FROM exploration_nodes WHERE task_id = ?",
            (self.task_id,),
        )
        return {int(r[0]): int(r[1]) for r in cur}

    # -- action records -------------------------------------------------------------

    def record_action(self, intent_id: int, tool: str, summary: str, status: str) -> int:
        with self._conn:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM action_records WHERE intent_id = ?",
                (intent_id,),
            ).fetchone()
            seq = int(row[0]) + 1
            self._conn.execute(
                "INSERT INTO action_records (task_id, intent_id, seq, tool, summary, status) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (self.task_id, intent_id, seq, tool, _one_line(summary), status),
            )
        return seq

    def actions(self, intent_id: int) -> list[ActionRecord]:
        cur = self._conn.execute(
            "SELECT intent_id, seq, tool, summary, status FROM action_records "
            "WHERE intent_id = ? AND task_id = ? ORDER BY seq",
            (intent_id, self.task_id),
        )
        return [ActionRecord(int(r[0]), int(r[1]), r[2], r[3], r[4]) for r in cur]

    # -- summaries --------------------------------------------------------------------

    def active_summaries(self) -> list[dict[str, Any]]:
        return [
            r
            for r in self.rows().values()
            if r["kind"] == NodeKind.SUMMARY.value and r["state"] == "active"
        ]

    def members(self, summary_id: int) -> list[int]:
        return self.children(summary_id, EdgeRelation.COVERS.value)

    def covered_ids(self) -> set[int]:
        out: set[int] = set()
        for s in self.active_summaries():
            out.update(self.members(int(s["id"])))
        return out

    def create_summary(self, block: Block, body: str, signature: str) -> int:
        """Write a summary node and its ``covers`` edges atomically. Members are untouched."""
        rows = self.rows()
        for m in block.members:
            if m not in rows:
                raise ValueError(f"member #{m} is not a node of this run")
            validate_edge(EdgeRelation.COVERS, NodeKind.SUMMARY, NodeKind(rows[m]["kind"]))
        payload = json.dumps(
            {"signature": signature, "members": list(block.members),
             "anchors": list(block.anchors)}
        )
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO exploration_nodes (task_id, kind, state, label, payload) "
                "VALUES (?, ?, 'active', ?, ?)",
                (self.task_id, NodeKind.SUMMARY.value, _one_line(body, 1200), payload),
            )
            sid = int(cur.lastrowid)
            self._conn.executemany(
                "INSERT INTO exploration_edges (relation, parent_id, child_id) VALUES (?, ?, ?)",
                [(EdgeRelation.COVERS.value, sid, m) for m in block.members],
            )
        return sid

    def supersede(self, summary_ids: Iterable[int]) -> None:
        """Retire summaries: state ``superseded`` and their ``covers`` edges dropped, in one
        transaction, so a member is never covered by two active summaries. Members and
        their evidence are never touched."""
        ids = [int(s) for s in summary_ids]
        if not ids:
            return
        with self._conn:
            for sid in ids:
                self._conn.execute(
                    "UPDATE exploration_nodes SET state = 'superseded', "
                    "content_version = content_version + 1 "
                    "WHERE id = ? AND task_id = ? AND kind = 'summary' AND state = 'active'",
                    (sid, self.task_id),
                )
                self._conn.execute(
                    "DELETE FROM exploration_edges WHERE parent_id = ? AND relation = ?",
                    (sid, EdgeRelation.COVERS.value),
                )
