# Proposal

## Why

ARES's knowledge graph was designed (ADR-0015, the `red-knowledge-graph` change) as a
**dual graph**: a per-run *exploration* layer (the Intentest fact-intent DAG — the agent's
reasoning memory) joined by *anchors* to a global *asset* layer (ARTEX's world model — the
canonical, deduplicated map of the target's attack surface). The exploration layer is now
wired into the live loop (`wire-red-dag-loop`), but the **asset layer is not**: the Store
exposes `upsert_asset` and `add_anchor`, both unit-tested and ARTEX-faithful, yet a code
search finds **zero calls** to them from anywhere in `src/ares/red/` outside the graph
package. Every live run therefore records **0 assets and 0 anchors** (verified on a real
Kali run): the agent re-derives the same endpoints across branches with no world model, and
"coverage" — how much of the discovered surface it has actually reasoned about — cannot be
computed. Half the designed memory is dead infrastructure. This change makes the asset layer
real in the running loop, so ARES's memory is the full dual graph it was specified to be.

## What Changes

- The live Red loop (`SdkReActEngine._GraphRecorder.record_probe`) will, after recording a
  probe's observed fact, **extract the asset(s) the probe touched** (endpoint `(url, method)`,
  and its service / host / root-domain) and register them with `Store.upsert_asset`,
  attributed to the run's `task_id`.
- Each produced **fact is anchored** to the asset(s) it concerns via `Store.add_anchor`, so
  the exploration (DAG) layer and the asset layer are actually joined — the anchor table
  stops being empty.
- A new **`Store.coverage(task_id)`** read helper computes *tested / total* assets (an asset
  is "tested" when ≥1 fact is anchored to it), broken down `by_type`, and `build_digest`
  surfaces **one coverage line** so the agent sees the map it is building (ARTEX §1.4 — a
  *floor*, not a goal: depth over breadth).
- A small, pure **asset-extraction helper** (new module) turns a probe
  (`command` + `target` + `observation`) into zero or more typed asset registrations. It is
  side-effect-free and independently unit-tested.

Scope enforcement is **unchanged**. Asset registration happens only for probes the
`GuardedRunner` already allowed to execute; the asset layer is *working memory*, never a gate
and never a path to reach a host. The scope allowlist (`docs/RULES_OF_ENGAGEMENT.md`,
`ScopeGuard`) remains the one true gate, untouched by this change.

### Out of scope (and why)

- **ARTEX planner/worker event loop** (catalog §2) — deferred by the QA audit ("when the
  planner/worker loop lands"); ARES keeps its OpenAI Agents SDK ReAct loop (ADR-0014). v2.
- **Undecided "new capabilities"** — CVE/advisory RAG, content/param fuzzing, subdomain
  OSINT, priv-esc (`docs/research/new-capabilities-gap.md`, explicitly *NOT decided*). Not
  this change.
- **Scope auto-attribution rules** (ARTEX §1.3 `company_scope`) — intentionally replaced by
  `ScopeGuard`; a single-target lab needs only the existing boolean in-scope check.
- **The live dual-graph UI** — a **follow-up change** (`red-dual-graph-ui`), so this PR stays
  one task = one PR.
- **Full recursive lineage / cold-node compaction / `explorations` task entity** — deferred
  by the QA audit; not required to populate assets/anchors/coverage.

This is **v1** (one Red agent, IDOR/SSRF, one deliberately vulnerable practice app).

## Capabilities

### New Capabilities
- `red-asset-graph`: The Red loop's use of the global **asset layer** of its knowledge
  graph — discovering assets from executed probes, anchoring facts to them, and reporting
  coverage of the discovered surface into the per-round digest. Companion to `red-dag-loop`
  (the exploration/reasoning layer); together they are ARES's dual-graph memory.

### Modified Capabilities
<!-- None. `red-dag-loop` gains a coverage line in its digest, but that is additive and
     specified here under red-asset-graph (the digest content about assets/coverage), not a
     change to red-dag-loop's existing requirements. -->

## Impact

- **Code:** `src/ares/red/sdk_engine.py` (`_GraphRecorder.record_probe` extended to extract +
  upsert + anchor); `src/ares/red/graph/store.py` (new `coverage(task_id)` read helper);
  `src/ares/red/graph/digest.py` (`build_digest` adds a coverage/known-assets line); a new
  pure extractor module `src/ares/red/graph/asset_extract.py`; `graph/__init__.py` export.
- **Decision record:** a new **ADR (proposed)** records the design decisions with evaluated
  alternatives (asset-extraction strategy; coverage denominator). `docs/DECISIONS.md` log
  updated. The PR stays **draft** until the ADR is accepted and a teammate reviews.
- **Tests:** new deterministic unit tests (temp SQLite, fake model/confirmer, no network) for
  the extractor, the asset/anchor wiring (a scripted IDOR flow leaves assets + anchors +
  coverage in the graph), and `coverage()`; existing graph/digest/engine tests stay green.
- **Scope/security:** no change to `GuardedRunner` / `ScopeGuard` / the allowlist. No new
  runtime dependency; no `cai-framework`. ARES stays MIT (clean-room: logic expressed in our
  own code, no ARTEX source copied).
- **Data:** the run's SQLite graph now contains `assets`, `asset_tasks`, and
  `exploration_anchors` rows (previously always empty), enabling the follow-up live UI.
