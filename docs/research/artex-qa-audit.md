# ARTEX fidelity QA audit — red-knowledge-graph

> **Provenance note (2026-12-02).** This audit read a clone of `jiwoochris/artex-global` with
> no recorded SHA. The files it cites (`db/schema.sql`, `db/exploration.go`, `db/assets.go`)
> are compared against pinned revisions in
> [artex-reference-selection.md](artex-reference-selection.md). `db/exploration.go` is
> unchanged in jiwoo since the common-ancestor fork point ([both-pins]) but differs substantially in `BaaRai/ARTEX`, so
> re-check its `file:line` references at the reference the human selects (roadmap T1.5).

**What this is.** A measured, code-level audit of the `red-knowledge-graph` implementation
against ARTEX's *actual code logic* (not the catalog's prose). For each implemented idea it
records: (a) how well our code follows the idea's core, and (b) how close our logic is to
ARTEX's, with ARTEX `file:line` references. Reading ARTEX here is **verification**, not
porting — fixes are our own Python expressing the same *logic*; ARES stays MIT.

ARTEX source audited (clone of `jiwoochris/artex-global`): `db/schema.sql`,
`db/exploration.go`, `db/assets.go`.

**Verdict:** 4 genuine logic divergences found and **fixed**; the rest are deliberate ARES
adaptations or deferred scope, documented below. Full suite after fixes: **129 passed**,
ruff clean.

---

## Fixed divergences

### F1 — Fact state conflated confidence (HIGH) — FIXED
- **ARTEX** (`db/schema.sql` `ck_node_state`): fact `state ∈ {confirmed, dismissed, origin}`;
  confidence (`observed/inferred`) lives in the node **payload**, orthogonal to state.
  `origin` is the protected seed/root fact every intent traces back to
  (`db/exploration.go:233-238`, `:467` goal+origin-fact never deleted).
- **Ours (before):** fact `state` WAS the confidence value (`observed/inferred/dismissed`) —
  we had no independent lifecycle state and no `origin` seed concept.
- **Fix:** decoupled. Fact lifecycle states are now `{active, dismissed, origin}` (we rename
  ARTEX's `confirmed` fact-state to `active` so it never collides with the finding verdict
  taxonomy); `confidence` stays its own `observed/inferred` field. `origin` is terminal
  (protected). `src/ares/red/graph/states.py`, `store.record_fact` (state `active`, confidence
  separate). Tests: `test_graph_states.py`, `test_graph_facts.py`.

### F2 — Asset list-attributes overwritten instead of unioned (MEDIUM) — FIXED
- **ARTEX** (`db/assets.go:297,379,545,757`): on upsert, list columns are merged by
  `ARRAY(SELECT DISTINCT unnest(existing || new))` — **union with dedup**; scalars use
  `COALESCE(new, existing)` (a null never erases). `task_ids` likewise unioned.
- **Ours (before):** `{**existing, **new}` on the attributes blob — a later registration
  **overwrote** every key, so a re-discovered endpoint's parameter list replaced the old one
  instead of accumulating.
- **Fix:** `_merge_attrs` unions list-valued attributes (order-preserving dedup) and keeps
  non-null scalars (COALESCE). `store.upsert_asset`. Tests:
  `test_list_attributes_union_on_reupsert`, `test_scalar_none_does_not_erase`.

### F3 — Edge integrity missing (MEDIUM) — FIXED
- **ARTEX** (`db/schema.sql:248-256`): edges carry `exploration_id` (task-scoped),
  `CHECK (src_id <> dst_id)` (no self-loop), and `ON CONFLICT (exploration_id, src, rel, dst)
  DO NOTHING` (dedup) (`db/exploration.go:259-262`).
- **Ours (before):** no self-loop check, no run-scoping, no dedup — an edge could join two
  nodes from different runs, loop a node to itself, or duplicate.
- **Fix:** `add_edge` rejects self-loops and cross-run endpoints (both `IllegalEdge`), and
  dedups via a unique `(relation, parent_id, child_id)` index + a `CHECK (parent_id <>
  child_id)`. `store.add_edge`, `_SCHEMA`. Tests: `test_edge_rejects_self_loop`,
  `test_edge_rejects_cross_run_endpoints`, `test_duplicate_edge_is_idempotent`.

### F4 — Intent `deleted` soft-delete state missing (LOW) — FIXED
- **ARTEX**: intent states include `deleted` (soft-delete, `delete_reason`). Ours omitted it.
- **Fix:** added `deleted` as a terminal state reachable from `open/running/paused`.
  `states.py`. Test: `test_intent_can_be_soft_deleted`.

---

## Verified correct (no change needed)

- **Edge direction** — ARTEX `Link(from, rel, to)` stores `src→dst` with src = the
  upstream/evidence node; `FindingLineage` (`db/exploration.go:1032-1071`) walks `dst→src`
  upward. Our `add_edge(relation, parent=evidence, child=derived)` matches exactly
  (`derived_from`: parent=fact→child=intent; `yields`: parent=intent→child=finding).
- **Asset dedup keys** — root_domain `(domain)`, ip `(ip)`, endpoint `(url, method)` match
  ARTEX's partial-unique indexes exactly. `task_ids` union matches (we use a join table;
  equivalent set-union semantics).
- **Fact/finding confirmation discipline** — ARTEX's `report_finding` forbids CVE/version/diff
  inference and requires a real triggered PoC; ours makes `confirmed` reachable *only* via the
  confirmer. Faithful, and stricter in ARES's favor.
- **Anchors** — `(node_id, asset_id)` join matches ARTEX. (Minor: ARTEX adds an index on
  `asset_id`; ours relies on the PK — negligible at SQLite scale.)

## Deliberate ARES adaptations (divergent by design, not defects)

- **Finding states** = ARES verdict taxonomy `{needs_validation, confirmed, rejected}` vs
  ARTEX's `{confirmed, dismissed}`. Intentional: ARES records a finding before confirmation
  and uses its own rule-#2 taxonomy; ARTEX only records already-triggered findings.
- **`app`/`service`/`subdomain` keys** — ARTEX keys `app` on `bundle_id/app_name` (installable
  apps), splits `service` into http/other, and keys `subdomain` on `(domain, record_type)`
  (DNS record modelling). ARES is web-focused: `app`/`service` keyed on `url`, `subdomain` on
  `host`. Reasonable domain narrowing; **noted** so it's a conscious choice, revisitable if
  ARES ever models DNS record types or non-web apps.
- **Store** — SQLite/stdlib vs ARTEX Postgres; **join table** for `task_ids` vs a GIN array.
  Equivalent logic, lighter footprint (design D2).

## Deferred (out of this slice; tracked for the follow-ups)

- **No `explorations`/task entity** with `status (open/achieved/failed)` and `round_no` — ARTEX
  models the run as a first-class row (`db/schema.sql:153-168`); we use a bare `task_id`
  string. Needed when the planner/worker loop and cold-node compaction land (round_no drives
  the compaction debounce).
- **`origin`-fact seeding** — the state exists now, but seeding the root fact at run start is
  loop-level and deferred with the loop.
- **Full recursive lineage** — ours exposes one-hop `justifying_facts`/`yielded_findings`;
  ARTEX's `FindingLineage` walks the whole `origin → … → finding` chain. Enhancement, not in
  this slice's spec.
- **`digest` kind / cold-node compaction** — deferred (context-management follow-up).
