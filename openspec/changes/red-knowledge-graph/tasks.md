# Tasks

> Scope: this change only (see [proposal.md](proposal.md) / [design.md](design.md)). Clean-room
> reimplementation of the ARTEX dual-graph *design* — no ARTEX source is copied; ARES stays MIT.
> The whole change is one PR. Groups are ordered implementation steps, each ≤ ~half a day and
> independently verifiable. Unit tests inject **fake data** (temp SQLite file, no network, no key,
> a fake confirmer) so CI stays deterministic, matching the project's existing test style. New code
> lives under `src/ares/red/graph/`; `GuardedRunner`/`ScopeGuard` and `confirm.py`'s verdict logic
> are NOT modified.

## 1. Package scaffolding

- [x] 1.1 Create the `src/ares/red/graph/` package with an `__init__.py` that exports the public
  names added in later groups (fill in as they land). Verify `python -c "import ares.red.graph"`
  succeeds under the dev install.

## 2. Pure correctness core (no I/O)

- [x] 2.1 In `src/ares/red/graph/types.py` define the fixed enums: `AssetType`
  (`root_domain`/`ip`/`subdomain`/`app`/`service`/`endpoint`), `NodeKind`
  (`begin`/`goal`/`intent`/`fact`/`finding`/`hint`), `EdgeRelation`
  (`spawns`/`derived_from`/`yields`/`proves`), `Confidence` (`observed`/`inferred`), and
  `Verdict` (`confirmed`/`needs_validation`/`rejected`). Verify `tests/test_graph_types.py`
  asserts each enum's exact member set and that an unknown value raises.
- [x] 2.2 In `src/ares/red/graph/states.py` define the per-kind legal states and a
  `transition(kind, current, target) -> new_state` validator that raises on an illegal transition
  (intent: `open→running→{done,blocked,exhausted,stopped,paused}`, `paused→open`; goal:
  `open→{met,abandoned}`; fact: `{observed,inferred,dismissed}`; finding verdict states;
  hint: `active→consumed`). Verify `tests/test_graph_states.py` covers one legal and one illegal
  transition per kind, including that a terminal intent cannot return to `running`.
- [x] 2.3 In `src/ares/red/graph/identity.py` implement the per-type asset natural key (e.g.
  endpoint = `(url, method)`, root_domain = `(domain)`) and the registration **validation guard**
  that rejects a bare TLD and an implausibly wide CIDR (`/0`, `/1`). This guard raises on malformed
  input only and makes no scope decision. Verify `tests/test_graph_identity.py` asserts equal
  assets share a key, and that `com` and a `/0` range are rejected.
- [x] 2.4 In `src/ares/red/graph/lineage.py` implement the edge-legality rule: reject an edge with
  an unknown relation, and reject a `derived_from` edge whose parent is not a `fact` or `finding`.
  Verify `tests/test_graph_lineage.py` asserts `intent derived_from fact` is accepted and
  `intent derived_from intent` is rejected.

## 3. The store (SQLite, behind a boundary)

- [x] 3.1 In `src/ares/red/graph/store.py` create a `Store(path)` that opens/creates the SQLite
  schema (assets with per-type **partial-unique indexes**, exploration_nodes, exploration_edges,
  exploration_anchors) and closes cleanly. Verify `tests/test_graph_store_schema.py` opens a temp
  file and asserts the expected tables/indexes exist.
- [x] 3.2 Implement `upsert_asset(...)`: validates via group 2, inserts or updates on the natural
  key (idempotent, no duplicate), and appends the run id to a `task_ids` back-ref. Verify
  `tests/test_graph_store_assets.py` asserts (a) registering the same endpoint twice yields one
  row, (b) a later registration merges new params, (c) two runs on one IP share the row with both
  run ids.
- [x] 3.3 Implement `add_node(...)` / `set_state(...)` / `add_edge(...)` routing through the group-2
  validators, and `add_anchor(node, asset)`. Verify `tests/test_graph_store_exploration.py` asserts
  nodes persist by kind, an illegal state change is rejected, an illegal edge is rejected, and an
  anchored fact is returned when querying its asset's nodes.

## 4. Fact/finding confirmation discipline

- [x] 4.1 Implement `record_fact(...)` requiring a `Confidence` and a non-empty one-line `evidence`
  (reject otherwise), and confirm negative observations store as facts. Verify
  `tests/test_graph_facts.py` asserts an empty-evidence fact is rejected and a "not injectable"
  negative fact stores with `confidence=inferred`.
- [x] 4.2 Implement the finding API so a `finding` is a distinct kind from a `fact`, and its verdict
  can only be set by passing a confirmer result object (built in `src/ares/red/confirm.py`) — there
  is no public path to write `verdict=confirmed` directly. Verify `tests/test_graph_findings.py`
  drives, with a **fake confirmer**: (a) a direct `confirmed` write is rejected; (b) a confirmer
  `confirmed` stamps the finding `confirmed`; (c) a confirmer `needs_validation` stamps
  `needs_validation`, not `confirmed`; (d) a "looks injectable" note cannot be stored as a finding.

## 5. Queries and persistence

- [x] 5.1 Add read helpers: lineage traversal (the fact that justified an intent; the finding it
  yielded), nodes anchored to an asset, and a run's nodes by kind. Verify `tests/test_graph_query.py`
  reconstructs `fact → intent → finding` lineage from stored edges.
- [x] 5.2 Confirm durability: data written by one `Store` instance is readable by a new instance on
  the same path. Verify `tests/test_graph_persistence.py` writes assets+facts, closes, reopens, and
  asserts they are retrievable.

## 6. Integration check

- [x] 6.1 Deterministic end-to-end test (`tests/test_graph_integration.py`, fake confirmer, temp
  store): register a `service` and an `endpoint`; record a `fact` (observed, with evidence); record
  an `intent` `derived_from` that fact and transition it `open→running→done`; have the fake confirmer
  return `confirmed` and record a `finding` the intent `yields`; reopen the store and assert the
  asset dedup held, the lineage is traversable, and the finding's verdict is `confirmed` only because
  the confirmer said so. Verify the single test exercises assets, exploration, anchors, state
  machine, lineage, confirmation discipline, and persistence together.

## Workflow follow-up

- Draft the adoption ADR in `docs/decisions/` (adopt ARTEX's dual-graph knowledge model; alternatives
  per [design.md](design.md) §Decisions) and log it in `docs/DECISIONS.md`. A human ratifies it — the
  PR stays in **draft** until it is `accepted`.
- Obtain one teammate review before merge ([AGENTS.md](../../../AGENTS.md) §5).
- Open the follow-up change that wires the graph into the live Red loop (engine reads/writes it
  mid-run) — explicitly out of scope here.
- Archive the change after the project's review requirements are satisfied (`/opsx:archive`) and
  verify the archived result.
