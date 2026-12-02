"""The SQLite-backed knowledge-graph store (the I/O edge of the dual graph).

This is the only module in the package that touches ``sqlite3`` (design D2/D3):
the pure correctness core (:mod:`~ares.red.graph.identity`,
:mod:`~ares.red.graph.states`, :mod:`~ares.red.graph.lineage`) stays I/O-free and
is *called* from here — the store never re-encodes those rules.

Schema:

* ``assets`` — the global, deduplicated asset graph. Dedup is enforced at the DB
  level by per-type **partial-unique indexes** on each type's natural-key
  columns. A join table ``asset_tasks`` records every run/task that touched an
  asset (assets are shared across runs, not copied).
* ``exploration_nodes`` — per-run reasoning nodes, by kind and state.
* ``exploration_edges`` — typed, directed lineage edges between nodes.
* ``exploration_anchors`` — links a node to zero or more assets it concerns.

The store is passive memory: it executes nothing against a target and makes no
network request; authorization/scope stays solely with the GuardedRunner.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any

from ares.findings import Finding
from ares.red.confirm import confirm as _default_confirm
from ares.red.graph.identity import natural_key, validate_asset
from ares.red.graph.lineage import IllegalEdge, validate_edge
from ares.red.graph.redaction import redact_graph_text
from ares.red.graph.states import IllegalTransition, legal_states, transition
from ares.red.graph.types import AssetType, Confidence, EdgeRelation, NodeKind, Verdict

if TYPE_CHECKING:
    from ares.red.engine import Target

__all__ = ["FindingDiscipline", "Store"]

# A confirmer: obtains a verdict for a finding by acting on its executed PoC.
# Matches ``ares.red.confirm.confirm``'s signature so a fake can be injected.
ConfirmFn = Callable[..., Verdict]


class FindingDiscipline(ValueError):
    """Raised when the fact/finding confirmation discipline is violated.

    Covers: a finding recorded without a proof-of-concept (an observation alone),
    and any attempt to write a finding's verdict to ``confirmed`` through a path
    other than :meth:`Store.record_finding` driving the confirmer (ARES rule #2 /
    design decision D4 — the confirmer is the sole authority for ``confirmed``).
    """


class UngroundedIntent(IllegalTransition):
    """Raised when an ungrounded intent is moved to ``running`` (ADR-0015 / G2).

    An intent may only be *authorized for execution* (``open``/``paused`` →
    ``running``) when it is grounded in a verified fact — a ``fact`` with
    confidence ``observed`` or state ``origin``, or a ``confirmed`` finding. A
    chain of ``inferred`` facts cannot self-authorize. This is a structural
    anti-hallucination / anti-injection guard on *intent authorization*; it is NOT
    a scope control — tool-level scope stays solely with the GuardedRunner. A
    subclass of :class:`~ares.red.graph.states.IllegalTransition` so callers that
    already treat an illegal move as refused see this as one too.
    """

# Natural-key fields that get their own columns (so the partial-unique indexes
# can be defined on them). Kept in step with identity._KEY_FIELDS by the tests.
_KEY_COLUMNS: tuple[str, ...] = ("domain", "ip", "host", "url", "method")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id          INTEGER PRIMARY KEY,
    type        TEXT NOT NULL,
    nkey        TEXT NOT NULL,
    domain      TEXT,
    ip          TEXT,
    host        TEXT,
    url         TEXT,
    method      TEXT,
    attributes  TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS asset_tasks (
    asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    task_id     TEXT NOT NULL,
    PRIMARY KEY (asset_id, task_id)
);

CREATE TABLE IF NOT EXISTS exploration_nodes (
    id          INTEGER PRIMARY KEY,
    task_id     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    state       TEXT,
    label       TEXT,
    confidence  TEXT,
    evidence    TEXT,
    verdict     TEXT,
    payload     TEXT
);

CREATE TABLE IF NOT EXISTS exploration_edges (
    id          INTEGER PRIMARY KEY,
    relation    TEXT NOT NULL,
    parent_id   INTEGER NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    child_id    INTEGER NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    CHECK (parent_id <> child_id)
);

CREATE TABLE IF NOT EXISTS exploration_anchors (
    node_id     INTEGER NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    asset_id    INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    PRIMARY KEY (node_id, asset_id)
);

-- Per-type partial-unique indexes: DB-level dedup on each type's natural key.
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_root_domain
    ON assets(domain) WHERE type = 'root_domain';
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_ip
    ON assets(ip) WHERE type = 'ip';
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_subdomain
    ON assets(host) WHERE type = 'subdomain';
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_app
    ON assets(url) WHERE type = 'app';
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_service
    ON assets(url) WHERE type = 'service';
CREATE UNIQUE INDEX IF NOT EXISTS ux_assets_endpoint
    ON assets(url, method) WHERE type = 'endpoint';

-- Edge dedup: at most one row per (relation, parent, child), mirroring ARTEX's
-- ON CONFLICT (exploration_id, src, rel, dst) DO NOTHING.
CREATE UNIQUE INDEX IF NOT EXISTS ux_edges_triple
    ON exploration_edges(relation, parent_id, child_id);
"""


# v2 tables (openspec ``add-v2-planner-engine``): a per-run planner round counter and one
# row per worker action (run, intent, sequence, tool, redacted summary, status).
_SCHEMA_V2 = """
CREATE TABLE IF NOT EXISTS run_rounds (
    task_id     TEXT PRIMARY KEY,
    round_no    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS action_records (
    id          INTEGER PRIMARY KEY,
    task_id     TEXT NOT NULL,
    intent_id   INTEGER NOT NULL REFERENCES exploration_nodes(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,
    tool        TEXT NOT NULL,
    summary     TEXT NOT NULL,
    status      TEXT NOT NULL,
    UNIQUE (intent_id, seq)
);
"""


class Store:
    """A SQLite-backed knowledge graph. Open with a filesystem path (or ``:memory:``).

    Use as a context manager, or call :meth:`close` when done. Concurrent writers
    are out of scope for v1 (single Red loop); the ``Store`` boundary keeps the
    engine off ``sqlite3`` specifics so a Postgres swap stays a later, local change.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        # check_same_thread=False: the SDK loop runs sync tool bodies in a worker thread
        # while the engine opened the store on the main thread. Access stays *serial* (the
        # loop awaits each tool before the next step and before the next model turn), so
        # there is no concurrent use — this only lifts sqlite3's same-thread guard, it does
        # not add real concurrency (still single-writer per v1's single Red loop).
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self._migrate_v2()
        self._conn.commit()

    def _migrate_v2(self) -> None:
        """Additive, idempotent v2 migration (openspec ``add-v2-planner-engine``, D4).

        Adds per-node ``content_version`` / ``cold_since_round`` columns when missing and the
        v2 tables. v1 never reads them, so v1 behaviour is unchanged on a migrated DB.
        """
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(exploration_nodes)")}
        if "content_version" not in cols:
            self._conn.execute(
                "ALTER TABLE exploration_nodes "
                "ADD COLUMN content_version INTEGER NOT NULL DEFAULT 0"
            )
        if "cold_since_round" not in cols:
            self._conn.execute("ALTER TABLE exploration_nodes ADD COLUMN cold_since_round INTEGER")
        self._conn.executescript(_SCHEMA_V2)

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # -- asset graph -------------------------------------------------------

    def upsert_asset(
        self,
        asset_type: AssetType,
        attrs: Mapping[str, Any],
        task_id: str,
    ) -> int:
        """Register an asset idempotently and return its row id.

        Validates via the pure guard (:func:`validate_asset` — raises
        :class:`~ares.red.graph.identity.InvalidAsset` on an implausible
        registration), deduplicates on the per-type natural key (a re-registration
        updates the existing row, never a duplicate), merges new attributes into
        the stored row, and records ``task_id`` in the ``asset_tasks`` back-ref so
        the shared asset lists every run that touched it. The normalized form is
        persisted (method upper-cased, as :func:`natural_key` returns).
        """
        asset_type = AssetType(asset_type)
        validate_asset(asset_type, attrs)
        key = natural_key(asset_type, attrs)  # (type, *normalized values)
        nkey = json.dumps(list(key))

        # Normalize the stored attributes (method upper-cased to match the key).
        norm_attrs = dict(attrs)
        if "method" in norm_attrs and norm_attrs["method"] is not None:
            norm_attrs["method"] = str(norm_attrs["method"]).upper()

        columns = {col: norm_attrs.get(col) for col in _KEY_COLUMNS}

        with self._conn:
            row = self._conn.execute(
                "SELECT id, attributes FROM assets WHERE nkey = ?", (nkey,)
            ).fetchone()
            if row is None:
                cur = self._conn.execute(
                    "INSERT INTO assets (type, nkey, domain, ip, host, url, method, "
                    "attributes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        asset_type.value,
                        nkey,
                        columns["domain"],
                        columns["ip"],
                        columns["host"],
                        columns["url"],
                        columns["method"],
                        json.dumps(norm_attrs),
                    ),
                )
                asset_id = int(cur.lastrowid)
            else:
                asset_id = int(row["id"])
                merged = _merge_attrs(json.loads(row["attributes"]), norm_attrs)
                self._conn.execute(
                    "UPDATE assets SET attributes = ?, domain = ?, ip = ?, host = ?, "
                    "url = ?, method = ? WHERE id = ?",
                    (
                        json.dumps(merged),
                        columns["domain"],
                        columns["ip"],
                        columns["host"],
                        columns["url"],
                        columns["method"],
                        asset_id,
                    ),
                )
            self._conn.execute(
                "INSERT OR IGNORE INTO asset_tasks (asset_id, task_id) VALUES (?, ?)",
                (asset_id, task_id),
            )
        return asset_id

    def get_asset(self, asset_id: int) -> dict[str, Any] | None:
        """Return an asset row (with merged ``attributes`` and its ``task_ids``)."""
        row = self._conn.execute(
            "SELECT * FROM assets WHERE id = ?", (asset_id,)
        ).fetchone()
        if row is None:
            return None
        return self._asset_to_dict(row)

    def asset_task_ids(self, asset_id: int) -> list[str]:
        """Return every run/task id that has touched this asset."""
        rows = self._conn.execute(
            "SELECT task_id FROM asset_tasks WHERE asset_id = ? ORDER BY task_id",
            (asset_id,),
        ).fetchall()
        return [r["task_id"] for r in rows]

    def coverage(self, task_id: str) -> dict[str, Any]:
        """Tiered coverage of a run's discovered asset surface (ADR-0018 contact-evidence ladder).

        Returns ``{"mentioned", "reached", "effect_verified", "by_type": {type: {...}}}``, per run:

        * **mentioned** — every discovered asset (registered in this run).
        * **reached** — assets with recorded contact: at least one ``fact`` anchored (a recorded
          exchange, Tier 2). The recorder also records a reached fact when the confirmer verifies
          an endpoint, so ``effect_verified ⊆ reached`` holds.
        * **effect_verified** — assets with a ``confirmed`` ``finding`` anchored (Tier 3).

        Tiers are derived from the anchored node's kind/verdict — no schema column — and are
        run-scoped (a shared asset reached by another run does not count). By construction
        ``effect_verified ≤ reached ≤ mentioned``. ``{..0.., by_type: {}}`` when nothing is found.
        """
        rows = self._conn.execute(
            "SELECT a.type AS type, "
            "EXISTS(SELECT 1 FROM exploration_anchors an "
            "  JOIN exploration_nodes n ON n.id = an.node_id "
            "  WHERE an.asset_id = a.id AND n.task_id = ? AND n.kind = ?) AS reached, "
            "EXISTS(SELECT 1 FROM exploration_anchors an "
            "  JOIN exploration_nodes n ON n.id = an.node_id "
            "  WHERE an.asset_id = a.id AND n.task_id = ? "
            "        AND n.kind = ? AND n.verdict = ?) AS verified "
            "FROM assets a JOIN asset_tasks t ON t.asset_id = a.id "
            "WHERE t.task_id = ?",
            (
                task_id, NodeKind.FACT.value,
                task_id, NodeKind.FINDING.value, Verdict.CONFIRMED.value,
                task_id,
            ),
        ).fetchall()
        by_type: dict[str, dict[str, int]] = {}
        mentioned = reached = verified = 0
        for row in rows:
            bucket = by_type.setdefault(
                row["type"], {"mentioned": 0, "reached": 0, "effect_verified": 0}
            )
            bucket["mentioned"] += 1
            mentioned += 1
            if row["reached"]:
                bucket["reached"] += 1
                reached += 1
            if row["verified"]:
                bucket["effect_verified"] += 1
                verified += 1
        return {
            "mentioned": mentioned,
            "reached": reached,
            "effect_verified": verified,
            "by_type": by_type,
        }

    # -- exploration graph -------------------------------------------------

    def add_node(
        self,
        task_id: str,
        kind: NodeKind,
        *,
        state: str | None = None,
        label: str | None = None,
        confidence: str | None = None,
        evidence: str | None = None,
        verdict: str | None = None,
    ) -> int:
        """Insert an exploration node of ``kind`` and return its id.

        ``kind`` is coerced to :class:`NodeKind` (an unknown kind raises). If
        ``state`` is given and the kind has a state machine, it is checked against
        the kind's legal states.

        This public path refuses to mint a ``finding`` node: findings are a
        distinct kind that may only be created through :meth:`record_finding`,
        which obtains the verdict from the confirmer. Any attempt to add a finding
        here (whether or not ``verdict`` is ``confirmed``) raises
        :class:`FindingDiscipline` — there is no public way to write a
        confirmed verdict directly (ARES rule #2 / D4). Use :meth:`record_fact`
        for an observation and :meth:`record_finding` for a vulnerability.
        """
        kind = NodeKind(kind)
        if kind is NodeKind.FINDING:
            raise FindingDiscipline(
                "a finding node may only be created via record_finding() so its "
                "verdict comes from the confirmer; it cannot be written directly"
            )
        if verdict is not None:
            raise FindingDiscipline("only a finding can carry a verdict")
        # An intent may not be minted directly in a runnable state: that would bypass the
        # grounding precondition (ADR-0015 / G2). It must be created open/paused and moved to
        # running via set_state, which enforces grounding for every entry to a runnable state.
        if kind is NodeKind.INTENT and state == "running":
            raise UngroundedIntent(
                "an intent cannot be created directly in 'running'; create it 'open' and "
                "authorize it via set_state so the grounding precondition is enforced"
            )
        with self._conn:
            return self._insert_node(
                task_id,
                kind,
                state=state,
                label=label,
                confidence=confidence,
                evidence=evidence,
            )

    def _insert_node(
        self,
        task_id: str,
        kind: NodeKind,
        *,
        state: str | None = None,
        label: str | None = None,
        confidence: str | None = None,
        evidence: str | None = None,
        verdict: str | None = None,
        payload: str | None = None,
    ) -> int:
        """Insert a node in the caller's transaction.

        The fact/finding discipline guards live in the public callers
        (:meth:`add_node`, :meth:`record_fact`, :meth:`record_finding`); this sink
        is the single place that writes a node row.
        """
        if state is not None and kind in _STATEFUL_KINDS and state not in legal_states(kind):
            raise IllegalTransition(f"{state!r} is not a legal state for {kind!r}")
        if label is not None:
            label = redact_graph_text(label)
        if evidence is not None:
            evidence = redact_graph_text(evidence)
        cur = self._conn.execute(
            "INSERT INTO exploration_nodes (task_id, kind, state, label, "
            "confidence, evidence, verdict, payload) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, kind.value, state, label, confidence, evidence, verdict, payload),
        )
        return int(cur.lastrowid)

    # -- fact / finding confirmation discipline ----------------------------

    def record_fact(
        self,
        task_id: str,
        *,
        confidence: Confidence | str,
        evidence: str,
        label: str | None = None,
        produced_by: int | None = None,
    ) -> int:
        """Record a ``fact`` node and return its id.

        A fact requires a :class:`~ares.red.graph.types.Confidence` (``observed``
        or ``inferred``; an unknown value raises) and a non-empty, single-line
        ``evidence`` string (empty/whitespace-only or multi-line evidence is
        rejected). A negative observation (for example "param X is not injectable")
        is an ordinary fact, typically ``inferred`` — it is NOT blocked. Confidence
        is a separate field from the fact's lifecycle ``state`` (which starts
        ``active``): the two are orthogonal, matching ARTEX.

        ``produced_by`` is the id of the ``intent`` this fact was discovered by: when
        given, the new fact and its ``produces`` edge are written in one transaction.
        The producer must be an existing intent in the same run. An edge to the
        newly inserted fact cannot close a cycle.
        """
        conf = Confidence(confidence)  # raises ValueError on unknown value
        if not evidence or not evidence.strip():
            raise FindingDiscipline("a fact requires a non-empty evidence string")
        if "\n" in evidence or "\r" in evidence:
            raise FindingDiscipline("fact evidence must be a single line")
        with self._conn:
            if produced_by is not None:
                self._precheck_producer(produced_by, task_id)
            fact_id = self._insert_node(
                task_id,
                NodeKind.FACT,
                state="active",
                label=label,
                confidence=conf.value,
                evidence=evidence,
            )
            if produced_by is not None:
                self._insert_edge(EdgeRelation.PRODUCES, produced_by, fact_id)
            return fact_id

    def _precheck_producer(self, produced_by: int, task_id: str) -> None:
        """Validate a ``produces`` edge from ``produced_by`` before the fact is inserted.

        Raises :class:`IllegalEdge` if the producer does not exist, belongs to another run, or
        is not an ``intent`` — so an invalid ``produced_by`` never leaves a committed fact.
        """
        row = self._conn.execute(
            "SELECT kind, task_id FROM exploration_nodes WHERE id = ?", (produced_by,)
        ).fetchone()
        if row is None:
            raise IllegalEdge(f"producer node {produced_by} does not exist")
        if row["task_id"] != task_id:
            raise IllegalEdge(
                f"producer {produced_by} belongs to run {row['task_id']!r}, not {task_id!r}"
            )
        validate_edge(EdgeRelation.PRODUCES, NodeKind(row["kind"]), NodeKind.FACT)

    def record_finding(
        self,
        finding: Finding,
        target: Target,
        task_id: str,
        *,
        confirm_fn: ConfirmFn = _default_confirm,
        guard: Any = None,
        http_get: Any = None,
    ) -> int:
        """Record a ``finding`` node for a run, stamped with the confirmer's verdict.

        This is the ONLY sanctioned path to a finding node. It requires
        ``finding.poc is not None`` — a finding without a proof-of-concept (an
        "observation alone" / "looks injectable" suspicion) is rejected with
        :class:`FindingDiscipline` and must instead be recorded via
        :meth:`record_fact`. The verdict is OBTAINED by calling
        ``confirm_fn(finding, target, guard=guard, http_get=http_get)`` (the
        confirmer, injectable for tests); the caller does not supply a verdict.
        The returned verdict is what the node is stamped with, so ``confirmed`` is
        reachable only when the confirmer said so.

        ``task_id`` associates the finding node with the run that produced it (the
        schema requires it; :class:`~ares.findings.Finding` carries no run id).
        """
        if finding.poc is None:
            raise FindingDiscipline(
                "a finding requires a proof-of-concept; an observation alone is a "
                "fact, not a finding — use record_fact()"
            )
        verdict = confirm_fn(finding, target, guard=guard, http_get=http_get)
        verdict = Verdict(verdict)  # normalize / reject a non-verdict return
        # Persist the whole finding (poc, vuln_class, severity, …), stamped with
        # the confirmer's verdict so the reconstructed model and the node column
        # agree — the confirmer, not the caller, owns the verdict.
        stamped = finding.model_copy(
            update={"verdict": verdict, "title": redact_graph_text(finding.title)}
        )
        with self._conn:
            return self._insert_node(
                task_id,
                NodeKind.FINDING,
                state=verdict.value,
                label=stamped.title,
                verdict=verdict.value,
                payload=stamped.model_dump_json(),
            )

    def get_finding(self, node_id: int) -> Finding | None:
        """Reconstruct the full :class:`~ares.findings.Finding` stored on a node.

        Returns ``None`` if the node does not exist, is not a ``finding``, or has
        no stored payload. The reconstructed finding carries the confirmer's
        verdict and its proof-of-concept, vuln class and severity intact.
        """
        row = self._conn.execute(
            "SELECT kind, payload FROM exploration_nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if row is None or row["kind"] != NodeKind.FINDING.value or row["payload"] is None:
            return None
        return Finding.model_validate_json(row["payload"])

    def set_state(self, node_id: int, target: str) -> str:
        """Transition a node to ``target`` via the pure validator; return the new state.

        Raises :class:`~ares.red.graph.states.IllegalTransition` when the move is
        illegal, :class:`FindingDiscipline` for finding nodes, and ``KeyError``
        for an unknown node. Finding state comes from the confirmer's verdict.
        """
        row = self._conn.execute(
            "SELECT kind, state FROM exploration_nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no exploration node with id {node_id}")
        kind = NodeKind(row["kind"])
        if kind is NodeKind.FINDING:
            raise FindingDiscipline("a finding's state is set by the confirmer's verdict")
        new_state = transition(kind, row["state"], target)  # raises if illegal
        # G2 precondition (ADR-0015): authorizing an intent to run requires it be
        # grounded in a verified fact. Checked AFTER transition legality, so an
        # illegal move still raises IllegalTransition; the node is left unchanged.
        if kind is NodeKind.INTENT and new_state == "running" and not self.is_grounded(node_id):
            raise UngroundedIntent(
                f"intent {node_id} is not grounded in a verified fact (observed/origin "
                f"fact or confirmed finding); it cannot be authorized to run"
            )
        with self._conn:
            self._conn.execute(
                "UPDATE exploration_nodes SET state = ?, "
                "content_version = content_version + 1 WHERE id = ?",
                (new_state, node_id),
            )
        return new_state

    def add_edge(self, relation: EdgeRelation | str, parent_id: int, child_id: int) -> int:
        """Add a directed edge ``parent -[relation]-> child`` and return its id.

        ``parent_id`` is the node the edge originates from (for ``derived_from``,
        the evidence the child is derived from). Routes through
        :func:`~ares.red.graph.lineage.validate_edge`, which raises
        :class:`~ares.red.graph.lineage.IllegalEdge` on an unknown relation or a
        ``derived_from`` edge whose parent is not a fact/finding.

        Integrity guards (ARTEX parity): a self-loop (``parent_id == child_id``) and
        an edge whose endpoints belong to different runs are both rejected with
        :class:`~ares.red.graph.lineage.IllegalEdge`; a duplicate
        ``(relation, parent, child)`` is idempotent (returns the existing edge id).
        """
        if parent_id == child_id:
            raise IllegalEdge("an edge cannot connect a node to itself")
        parent_kind, parent_task = self._node_kind_task(parent_id)
        child_kind, child_task = self._node_kind_task(child_id)
        if parent_task != child_task:
            raise IllegalEdge(
                f"edge endpoints belong to different runs ({parent_task!r} vs "
                f"{child_task!r}); an edge stays within one run's exploration graph"
            )
        rel = validate_edge(relation, parent_kind, child_kind)  # raises if illegal
        # Acyclicity (Intentest / OpenSpec): reject an edge that would close a cycle — the
        # child must not already reach the parent (a fact cannot justify the intent that
        # produced it). Self-loops are already rejected above.
        if self._reaches(child_id, parent_id):
            raise IllegalEdge(
                f"edge {rel.value} {parent_id}->{child_id} would create a cycle "
                f"({child_id} already reaches {parent_id}); the graph must stay acyclic"
            )
        with self._conn:
            return self._insert_edge(rel, parent_id, child_id)

    def _insert_edge(self, relation: EdgeRelation, parent_id: int, child_id: int) -> int:
        """Write a validated edge in the caller's transaction."""
        key = (relation.value, parent_id, child_id)
        self._conn.execute(
            "INSERT INTO exploration_edges (relation, parent_id, child_id) VALUES (?, ?, ?) "
            "ON CONFLICT (relation, parent_id, child_id) DO NOTHING",
            key,
        )
        row = self._conn.execute(
            "SELECT id FROM exploration_edges WHERE relation = ? "
            "AND parent_id = ? AND child_id = ?",
            key,
        ).fetchone()
        if row is None:
            raise sqlite3.IntegrityError("the validated exploration edge was not written")
        return int(row["id"])

    def _reaches(self, src: int, dst: int) -> bool:
        """Whether ``dst`` is reachable from ``src`` by following directed edges (DFS in SQL)."""
        row = self._conn.execute(
            "WITH RECURSIVE reach(id) AS ("
            "  SELECT child_id FROM exploration_edges WHERE parent_id = ? "
            "  UNION "
            "  SELECT e.child_id FROM exploration_edges e JOIN reach r ON e.parent_id = r.id"
            ") SELECT 1 FROM reach WHERE id = ? LIMIT 1",
            (src, dst),
        ).fetchone()
        return row is not None

    def add_anchor(self, node_id: int, asset_id: int) -> None:
        """Anchor an exploration node to an asset registered in the same run."""
        with self._conn:
            _, task_id = self._node_kind_task(node_id)
            membership = self._conn.execute(
                "SELECT 1 FROM asset_tasks WHERE asset_id = ? AND task_id = ?",
                (asset_id, task_id),
            ).fetchone()
            if membership is None:
                raise IllegalEdge("the asset is not registered in the exploration node's run")
            self._conn.execute(
                "INSERT OR IGNORE INTO exploration_anchors (node_id, asset_id) "
                "VALUES (?, ?)",
                (node_id, asset_id),
            )

    def get_node(self, node_id: int) -> dict[str, Any] | None:
        """Return an exploration node row as a dict, or ``None`` if absent."""
        row = self._conn.execute(
            "SELECT * FROM exploration_nodes WHERE id = ?", (node_id,)
        ).fetchone()
        return dict(row) if row is not None else None

    def nodes_for_asset(self, asset_id: int) -> list[dict[str, Any]]:
        """Return anchored nodes from runs in which the asset is registered."""
        rows = self._conn.execute(
            "SELECT n.* FROM exploration_nodes n "
            "JOIN exploration_anchors a ON a.node_id = n.id "
            "JOIN asset_tasks t ON t.asset_id = a.asset_id AND t.task_id = n.task_id "
            "WHERE a.asset_id = ? ORDER BY n.id",
            (asset_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def nodes_by_kind(self, task_id: str, kind: NodeKind) -> list[dict[str, Any]]:
        """Return a run's exploration nodes of a given kind."""
        kind = NodeKind(kind)
        rows = self._conn.execute(
            "SELECT * FROM exploration_nodes WHERE task_id = ? AND kind = ? "
            "ORDER BY id",
            (task_id, kind.value),
        ).fetchall()
        return [dict(r) for r in rows]

    # -- lineage traversal -------------------------------------------------

    def neighbors(
        self,
        node_id: int,
        relation: EdgeRelation | str,
        *,
        direction: str,
    ) -> list[dict[str, Any]]:
        """Return nodes reachable from ``node_id`` along ``relation`` edges.

        ``direction`` is ``"out"`` (follow edges where ``node_id`` is the parent,
        returning the children) or ``"in"`` (follow edges where ``node_id`` is the
        child, returning the parents). Raises ``ValueError`` on an unknown
        direction or relation.
        """
        rel = EdgeRelation(relation)
        if direction == "out":
            query = (
                "SELECT n.* FROM exploration_nodes n "
                "JOIN exploration_edges e ON e.child_id = n.id "
                "WHERE e.parent_id = ? AND e.relation = ? ORDER BY n.id"
            )
        elif direction == "in":
            query = (
                "SELECT n.* FROM exploration_nodes n "
                "JOIN exploration_edges e ON e.parent_id = n.id "
                "WHERE e.child_id = ? AND e.relation = ? ORDER BY n.id"
            )
        else:
            raise ValueError(f"direction must be 'in' or 'out', got {direction!r}")
        rows = self._conn.execute(query, (node_id, rel.value)).fetchall()
        return [dict(r) for r in rows]

    def justifying_facts(self, intent_id: int) -> list[dict[str, Any]]:
        """Return the fact(s) an intent was ``derived_from`` (its evidence).

        A ``derived_from`` edge points parent(evidence) -> child(intent), so the
        justifying facts are the parents of the intent's incoming derived_from
        edges, filtered to the ``fact`` kind.
        """
        return [
            n
            for n in self.neighbors(intent_id, EdgeRelation.DERIVED_FROM, direction="in")
            if n["kind"] == NodeKind.FACT.value
        ]

    def is_grounded(self, intent_id: int) -> bool:
        """Whether an intent is grounded enough to be *authorized to run* (ADR-0015 / G2).

        True iff the intent has at least one incoming ``derived_from`` edge from a
        **verified** justification: a ``fact`` whose confidence is ``observed`` or whose
        lifecycle state is ``origin`` (the protected seed), or a ``finding`` whose verdict
        is ``confirmed``. A fact of confidence ``inferred`` alone does NOT ground an intent,
        so a chain of pure inference cannot self-authorize execution — mirroring Intentest's
        "every intent must be triggered by already-verified facts". Pure read; no side
        effect. The authorization gate lives in :meth:`set_state`.
        """
        parents = self.neighbors(intent_id, EdgeRelation.DERIVED_FROM, direction="in")
        for p in parents:
            # A dismissed (retracted) fact no longer grounds anything — it is excluded from the
            # digest, so the state machine and the model must agree it carries no weight.
            if p["kind"] == NodeKind.FACT.value and p["state"] != "dismissed":
                if p["confidence"] == Confidence.OBSERVED.value or p["state"] == "origin":
                    return True
            elif p["kind"] == NodeKind.FINDING.value and p["verdict"] == Verdict.CONFIRMED.value:
                return True
        return False

    def yielded_findings(self, intent_id: int) -> list[dict[str, Any]]:
        """Return the finding(s) an intent ``yields``.

        A ``yields`` edge points parent(intent) -> child(finding), so the yielded
        findings are the children of the intent's outgoing yields edges.
        """
        return [
            n
            for n in self.neighbors(intent_id, EdgeRelation.YIELDS, direction="out")
            if n["kind"] == NodeKind.FINDING.value
        ]

    # -- internals ---------------------------------------------------------

    def _node_kind(self, node_id: int) -> NodeKind:
        row = self._conn.execute(
            "SELECT kind FROM exploration_nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no exploration node with id {node_id}")
        return NodeKind(row["kind"])

    def _node_kind_task(self, node_id: int) -> tuple[NodeKind, str]:
        row = self._conn.execute(
            "SELECT kind, task_id FROM exploration_nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"no exploration node with id {node_id}")
        return NodeKind(row["kind"]), row["task_id"]

    def _asset_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["attributes"] = json.loads(data["attributes"])
        data["task_ids"] = self.asset_task_ids(int(row["id"]))
        return data


# Node kinds that carry a lifecycle (have a state machine). ``begin`` has none.
_STATEFUL_KINDS: frozenset[NodeKind] = frozenset(
    {
        NodeKind.GOAL,
        NodeKind.INTENT,
        NodeKind.FACT,
        NodeKind.FINDING,
        NodeKind.HINT,
        NodeKind.SUMMARY,
    }
)


def _merge_attrs(existing: dict[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """Merge new attributes into existing ones the way ARTEX's upsert does.

    List-valued attributes (e.g. ``params``, ``technologies``, ``auth``) are
    UNIONED with order-preserving dedup — re-discovering an endpoint with a
    different parameter subset accumulates the union rather than overwriting it
    (ARTEX: ``ARRAY(SELECT DISTINCT unnest(existing || new))``). Scalar attributes
    are keep-non-null: a new non-``None`` value wins, but a ``None`` never erases an
    existing value (ARTEX: ``COALESCE(new, existing)``).
    """
    out = dict(existing)
    for key, value in new.items():
        if isinstance(value, list):
            base = out.get(key)
            merged = list(base) if isinstance(base, list) else []
            for item in value:
                if item not in merged:
                    merged.append(item)
            out[key] = merged
        elif value is not None:
            out[key] = value
        # value is None and key already present -> keep the existing value.
    return out
