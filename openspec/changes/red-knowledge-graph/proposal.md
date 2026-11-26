# Proposal

## Why

Today the Red agent's only memory is its reasoning transcript: each run is a flat
scrollback that is re-summarized as context fills, with no durable, queryable record of
*what has been discovered* or *how a conclusion was reached*. A red-team loop re-discovers
the same hosts and endpoints across branches, cannot cheaply answer "has this already been
found?", and keeps its confirmation discipline (CLAUDE.md rule #2) only as prose in a
prompt. The open-source pentest framework **ARTEX** solves exactly this with a persistent
**dual-graph** knowledge model; a clean-room study of its design
([docs/research/artex-idea-catalog.md](../../../docs/research/artex-idea-catalog.md))
found the graph model to be its single most load-bearing idea and the natural substrate
for everything the iterative Red↔Blue loop ([ADR-0011](../../../docs/decisions/0011-ares-iterative-hardening-loop.md))
will later need. This change gives ARES that substrate, and in doing so makes
"confirmed requires an executed PoC" a **structural** property of the data model rather
than a prompt instruction.

> **Clean-room / licensing note.** ARTEX is **AGPL-3.0**; ARES is **MIT** and stays MIT.
> Nothing here is a port of ARTEX source. The catalog and this change describe ARTEX's
> *ideas, data model and logic* re-expressed in our own words for an independent Python
> implementation. Adopting the design is a decision for the vault
> ([docs/DECISION_PROCESS.md](../../../docs/DECISION_PROCESS.md)); this proposal records the
> alternatives in [design.md](design.md) and is a recommendation, not a ratified choice.

## What Changes

- **Add a persistent, typed knowledge graph** for the Red agent, as a new module under
  `src/ares/red/` (e.g. `src/ares/red/graph/`), backed by SQLite (stdlib, no new runtime
  dependency) so a run's knowledge survives and is queryable.
- **Global Asset Graph** — one typed asset table (`root_domain`, `ip`, `subdomain`,
  `app`, `service`, `endpoint`) with idempotent per-type **upsert + partial-unique dedup**
  (re-discovering the same asset is an update, not a duplicate) and a `task_ids` back-ref
  so one asset can belong to many runs without copies.
- **Per-task Exploration Graph** — typed reasoning nodes (`begin`, `goal`, `intent`,
  `fact`, `finding`, `hint`) with **typed lineage edges** (`derived_from`, `yields`,
  `proves`, `spawns`) and an explicit, **validated per-kind state machine** (an illegal
  transition raises, never silently corrupts the graph).
- **`exploration_anchors`** — the single join linking any exploration node to the asset(s)
  it concerns, so coverage and "what have we touched" are answerable from structure, not
  free text.
- **Fact-vs-finding split, enforced structurally** — a `fact` (any observation, including
  negative ones, tagged `confidence: observed | inferred`, with a mandatory one-line
  `evidence` field) is distinct from a `finding` (a confirmed vulnerability). A `finding`
  only reaches a confirmed state through ARES's **existing confirmer**
  ([src/ares/red/confirm.py](../../../src/ares/red/confirm.py)); its verdict uses the
  project taxonomy **`confirmed / needs_validation / rejected`** — the graph cannot mint a
  "confirmed" finding on an LLM's say-so.
- **No change to scope enforcement.** This change adds *memory*, not *tool access*. The
  graph never executes anything; `GuardedRunner` / `ScopeGuard` remain the sole authority
  for what may run. An asset being "in scope" defers to
  [docs/RULES_OF_ENGAGEMENT.md](../../../docs/RULES_OF_ENGAGEMENT.md), not to any new
  inference layer. A cheap **validation guard** (reject bare TLDs / absurdly wide CIDRs on
  asset registration) is added as a correctness check, never as a scope grant.
- No **BREAKING** change: the `RedEngine` seam, `Finding` schema, and CLI surface are
  untouched. Wiring the graph *into* the live loop is deliberately left to a follow-up.

### Out of scope (future work, separate changes)

The ARTEX catalog contains ~20 ideas; this change is the **foundation slice only**. The
following are explicitly deferred and remain v2 unless a later proposal targets them:

- The **event-driven planner/worker loop** and any **multi-worker** coordination — a
  multi-agent split, out of scope for v1 per the project constraints.
- The **deterministic enrichment engine** (DNS/HTTP auto-probe), the **recording MITM
  proxy** + traffic store, the **api-recon** SPA-hooking skill, **cold-node digest
  compaction**, **deadline settlement**, the **interactive-shell split**, **tool-catalog
  overrides**, and **name-drift aliasing**.
- **Wiring the graph into the running Red loop** (having the engine read/write it mid-run)
  — a follow-up once the data model is reviewed and merged.

## Capabilities

### New Capabilities
- `red-knowledge-graph`: the Red agent's persistent, typed knowledge model — the global
  Asset Graph, the per-task Exploration Graph, their anchor link, and the structural
  fact-vs-finding confirmation discipline wired through the confirmer.

### Modified Capabilities
None.

## Impact

- **New code:** a graph package under `src/ares/red/` (schema, typed models, upsert/dedup,
  state-machine validators, anchor + query helpers, confirmer binding) plus unit tests
  that inject fake data (no network, no key) in the project's existing deterministic style.
- **Dependencies:** none new — SQLite is stdlib. (A heavier store stays a later option; see
  [design.md](design.md).)
- **Existing code:** `confirm.py` is *read* and bound to, not modified in its verdict
  logic; `findings.py` structures are reused. `GuardedRunner` / `ScopeGuard` are untouched.
- **Decision vault:** needs an ADR recording the adoption of ARTEX's graph model with the
  evaluated alternatives in [design.md](design.md); the PR stays in draft until that ADR is
  `accepted` and a teammate review lands, per [AGENTS.md](../../../AGENTS.md) §5.
