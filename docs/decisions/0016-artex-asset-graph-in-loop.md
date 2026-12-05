---
id: ADR-0016
title: "Wire ARTEX's asset graph + anchors + coverage into the live Red loop"
status: proposed
date: "2026-11-29"
deciders: []
area: [red]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0016 — Wire ARTEX's asset graph into the live loop

> **Status: proposed.** Per [CLAUDE.md](../../CLAUDE.md) rule 3 and the decision
> process, this records the decision points and recommends an option; it is **not
> ratified**. The implementation lands behind it as a specs-first OpenSpec change
> (`wire-artex-asset-graph`) on a **draft** PR that stays unmerged until Dani ratifies
> this ADR, a teammate reviews, and the end-to-end run has populated assets/anchors/
> coverage. The agent does not vote or merge on the team's behalf.

> **Builds on** the `red-knowledge-graph` change (the ARTEX-derived dual graph) and its
> QA audit ([artex-qa-audit](../research/artex-qa-audit.md)), and on
> [ADR-0015](0015-intentest-fact-intent-dag.md) (the exploration/DAG layer, now wired).
> It does not change the verdict taxonomy, the confirmer, or scope enforcement.

## Decision point

The dual graph was designed as two layers joined by anchors: a per-run **exploration**
layer (Intentest DAG — reasoning memory, now wired by `wire-red-dag-loop`) and a global
**asset** layer (ARTEX world model). The asset layer's Store API — `upsert_asset`,
`add_anchor` — is implemented and QA-audited ARTEX-faithful, but **the live loop never
calls it**: a code search finds zero calls from `src/ares/red/` outside the graph package,
and every real run records **0 assets, 0 anchors** (verified on a Kali run). Coverage of
the discovered surface therefore cannot be computed, and the agent re-derives the same
endpoints with no world model.

**Should the asset layer be wired into the live loop, and how?** Three sub-decisions below.

## Background: what's present vs missing

- **Present & tested:** `Store.upsert_asset(type, attrs, task_id)` (dedup on each type's
  natural key — `endpoint (url,method)`, `service/app (url)`, `subdomain (host)`,
  `root_domain (domain)`, `ip`; attribute union/COALESCE), `Store.add_anchor(node_id,
  asset_id)`, the `assets`/`asset_tasks`/`exploration_anchors` tables and partial-unique
  indexes. QA audit: 129 passed.
- **Missing:** any caller. `SdkReActEngine._GraphRecorder.record_probe` records a fact per
  probe but registers no asset and writes no anchor; `build_digest` reports no coverage;
  there is no `Store.coverage(...)`.

Out of scope here (deferred by the QA audit / undecided): the ARTEX **planner/worker event
loop**, the **new capabilities** (CVE-RAG, fuzzing, priv-esc — `new-capabilities-gap.md`,
explicitly not decided), scope auto-attribution rules (ARTEX uses `ScopeGuard` instead), and
the live dual-graph **UI** (its own follow-up change).

## Sub-decisions, options, and recommendation

### DP1 — How a probe becomes assets

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **A. Parse the command string** — extract every `http(s)://` URL from `run_command`'s `command` (+ the `target` fallback), method from `-X/--request` (default GET); emit endpoint/service/host/domain | the command is the exact thing `GuardedRunner` executed, so assets faithfully describe what actually ran; no network; stdlib only; bad parses yield **zero** assets, never wrong ones | shell is messy (loops, pipes, quoting) — handled with `shlex` + extract-all-URLs, covered by unit tests over representative shapes | **Recommended** |
| B. Parse the observation (HTTP response) | status/headers available | our observation is `"[exit N] <stdout>"`, not a parsed response; recovering the requested URL/method from arbitrary stdout is lossier than reading the command | Rejected as primary (fold in exit/status as an attribute only) |
| C. Structured tool contract (model passes url/method/params) | explicit | burdens the model and lets it *misdeclare* what it hit, decoupling the record from what ran; changes a stable tool surface | Rejected |

Differentiator is extraction **correctness**, which unit tests measure directly (not a timed
benchmark). Anchoring is at **endpoint** granularity (ARTEX's `(url,method)` key); service/
host/domain are registered for a complete world model but coverage is measured on endpoints.

### DP2 — Coverage denominator

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **A. Discovered-only** — `tested = assets with ≥1 anchored fact`, `total = assets found so far`, `by_type` | honest with no oracle; answers "of what I've found, how much have I tested?"; rises as the agent both discovers and tests | not an absolute surface-coverage number | **Recommended** |
| B. Seed the denominator from an expected-asset manifest | an absolute number | no trustworthy seed for a black-box target; a seed would re-introduce the exact attack-surface spoon-feeding we are removing, and invite gaming the metric | Rejected for v1 (helper can take an optional denominator later) |

Coverage is surfaced in the digest as a **floor, not a goal** (ARTEX §1.4 — depth over
breadth), exposing no internal scores.

### DP3 — Failure handling

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **A. Swallow extraction/registration errors** — a malformed URL, `validate_asset` rejection, or extractor bug is caught; the probe's fact is still recorded and the loop continues | the asset layer is an *aid*, never a correctness dependency; a bug must not fail an otherwise-good run or lose a finding | a silent miss adds no asset (acceptable: it's working memory) | **Recommended** |
| B. Propagate errors | louder | an asset bug could abort a real run / drop a confirmed finding | Rejected |

## Benchmark needed?

**Yes, as part of the ADR-0015 end-to-end run.** The signal is that a recon-blind run on a
real web target (Juice Shop on Kali) populates `assets`/`asset_tasks`/`exploration_anchors`
and that coverage rises as the agent discovers and tests endpoints — demonstrating the asset
layer is live, not dead infrastructure. Whether the asset layer *improves* solvability/
efficiency is a later ablation (asset-on/off), not a gate on this wiring.

## Decision (proposed)

**Wire the asset layer into the live loop: DP1-A (parse the command), DP2-A (discovered-only
coverage), DP3-A (swallow errors).** Register endpoint/service/host/domain per executed probe,
anchor the produced fact to the endpoint, add `Store.coverage(task_id)`, and surface one
coverage line in the digest. Scope enforcement unchanged. Awaiting Dani's ratification.

## Consequences

- A pure `asset_extract` module, a `Store.coverage` read helper, a digest coverage line, and
  asset/anchor calls in `_GraphRecorder.record_probe` are added. Lands as its own specs-first
  OpenSpec change (`wire-artex-asset-graph`) on its own **draft** PR, stacked on
  `wire-red-dag-loop`.
- The draft PR **stays unmerged** until this ADR is ratified, a teammate reviews, and the
  end-to-end run confirms population (decision-log rule).
- **Revisit if:** command-parse extraction proves too lossy on real recon flows (consider
  adding observation-parse enrichment), or discovered-only coverage misleads (consider an
  optional seeded denominator).

## Links

- ARTEX idea catalog: [artex-idea-catalog](../research/artex-idea-catalog.md) §1.1/§1.3/§1.4
- ARTEX QA audit: [artex-qa-audit](../research/artex-qa-audit.md)
- Builds on: [ADR-0015 Intentest DAG](0015-intentest-fact-intent-dag.md) ·
  [ADR-0014 SDK loop](0014-red-loop-substrate-sdk.md)
- Process: [DECISION_PROCESS.md](../DECISION_PROCESS.md) · Log: [DECISIONS.md](../DECISIONS.md)
