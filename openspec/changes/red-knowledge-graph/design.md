# Design

## Context

See [proposal.md](proposal.md) — Why. The Red agent today keeps only a reasoning
transcript. This change adds a durable, typed knowledge model, clean-room reimplemented in
Python from the ARTEX study
([docs/research/artex-idea-catalog.md](../../../docs/research/artex-idea-catalog.md)).
Constraints that shape the approach:

- **MIT ↔ AGPL.** ARTEX is AGPL-3.0; ARES is MIT. We reimplement the *design* from the
  catalog, not ARTEX source. No ARTEX code is copied.
- **GuardedRunner is the sole scope authority** (CLAUDE.md rule #1). The graph is passive
  memory and must never become an execution path or a second scope mechanism.
- **"Confirmed" is structural** (CLAUDE.md rule #2). The confirmer
  ([src/ares/red/confirm.py](../../../src/ares/red/confirm.py)) is the only path to a
  `confirmed` finding; its verdict taxonomy is `confirmed / needs_validation / rejected`.
- **v1 is a single Red loop.** This is a memory substrate for that loop, not a multi-agent
  split (which stays v2).

## Goals / Non-Goals

**Goals:**
- A queryable, persistent dual-graph (Asset + Exploration) with typed nodes/edges and
  validated per-kind state machines.
- The fact/finding/confidence/evidence discipline enforced in code, bound to the confirmer.
- A pure, DB-independent core for the parts whose correctness matters most (identity/dedup,
  state-transition legality, lineage rules) so they are unit-testable without I/O.

**Non-Goals (design-level, beyond the proposal's scope list):**
- No ORM or web framework. No async. No daemon. This is a library the loop will later call.
- No coverage/compaction/enrichment logic yet — only the data model they will sit on.

## Decisions

### D1 — Adopt ARTEX's dual-graph model (vs. the alternatives)

**Decision (lean, pending ADR):** reimplement ARTEX's two-graph split — a global, typed,
deduplicated **Asset Graph** and a per-run **Exploration Graph** of reasoning nodes, linked
by an anchor table.

Alternatives considered:
- **Flat scrollback memory (status quo).** Keep summarizing the transcript. Rejected: no
  dedup, no "already found?" query, no structural confirmation discipline — the exact gaps
  this change exists to close.
- **A single combined graph** (assets and reasoning as one node set). Rejected: assets are
  long-lived and cross-run; reasoning is per-run and disposable. One table forces either
  duplicated assets per run or reasoning nodes leaking across runs. The split keeps asset
  identity global and reasoning scoped, which is the whole point of the anchor link.
- **No persistent memory** (in-process objects only). Rejected: a lab engagement spans
  processes/steps; the confirmer and later loop need to read what an earlier step wrote.

### D2 — SQLite (stdlib) as the store

**Decision:** back the graph with SQLite via the stdlib `sqlite3` module.

Rationale: zero new runtime dependency (ARTEX uses Postgres; we do not inherit that),
single-file durability, good enough for a single-loop v1, and SQL partial-unique indexes
give the per-type dedup directly. Alternatives: Postgres (rejected for v1 — operational
weight, a real dependency, unneeded without concurrent writers); JSON/pickle files
(rejected — no dedup/index/query, hand-rolled consistency). A `Store` boundary keeps the
engine code off `sqlite3` specifics so Postgres stays a later swap if multi-worker v2
arrives.

### D3 — Keep the correctness core pure, push I/O to the edge

**Decision:** model node kinds, legal states/transitions, edge-relation legality, and
per-type asset identity as pure Python (enums + small validator functions). The `Store`
does persistence; it calls the pure validators, it does not re-encode the rules.

Rationale: the catalog flags state-machine legality and the "intent derives only from
fact/finding" lineage rule as the correctness-sensitive parts. Pure functions make them
unit-testable with fake data (no DB, no network, no key) — the project's existing test
style — and let the DB layer stay thin.

### D4 — The confirmer owns the `confirmed` verdict; the graph cannot mint it

**Decision:** the finding API accepts a verdict only as the output of `confirm()`. There is
no public path to write `verdict = confirmed` directly; an attempt is rejected. Facts and
findings are separate kinds, and a finding records the confirmer's verdict verbatim.

Rationale: makes CLAUDE.md rule #2 a property of the type, not a prompt. Alternative — a
free `verdict` field the caller sets — rejected: it reintroduces "confirmed on an LLM's
say-so," the exact failure the rule forbids.

### D5 — Scope stays with GuardedRunner; the graph only validates plausibility

**Decision:** "in scope" is not a graph concept. The validation guard (D-level: reject bare
TLDs, implausibly wide CIDRs) is a *correctness* check on registration, explicitly not an
authorization decision. Authorization remains `docs/RULES_OF_ENGAGEMENT.md` enforced by
GuardedRunner.

Rationale: two scope mechanisms is how a bypass gets born. One authority only.

## Risks / Trade-offs

- **Risk: the graph becomes a shadow scope layer.** → Mitigation: it executes nothing and
  stores no allow/deny; the validation guard raises on malformed input only, and a spec
  scenario asserts storing an asset triggers no target interaction.
- **Risk: clean-room line gets blurred under "cross-reference against ARTEX."** →
  Mitigation: the Implementor works from this spec, not from ARTEX source open in the
  editor; cross-referencing is a *behavioral* check (same outcome), not a copy check. The
  AGPL boundary is recorded here and in the catalog.
- **Risk: SQLite is outgrown by a multi-worker v2.** → Mitigation: the `Store` boundary
  isolates `sqlite3`; swapping to Postgres later touches one layer, not the engine.
- **Risk: scope creep into the loop/enrichment.** → Mitigation: the proposal's out-of-scope
  list is explicit; this change ships the data model and its confirmer binding only, with
  no wiring into the live loop.
- **Trade-off: SQLite + stdlib means no server-side concurrency.** Acceptable for a single
  v1 loop; revisited only if v2 adds concurrent workers.

## Migration Plan

Additive only. New module under `src/ares/red/`; no existing behavior changes, no data
migration. Rollback is deletion of the new module and its store file. The PR stays in
**draft** until the adoption ADR is `accepted` and a teammate review lands
([AGENTS.md](../../../AGENTS.md) §5).

## Open Questions

- Exact on-disk store location/lifecycle (per-run file vs. shared) — a wiring detail for
  the follow-up that connects the graph to the loop; it does not change these specs or the
  task breakdown.
