---
id: ADR-0015
title: "Adopt Intentest's fact-intent DAG into the Red knowledge graph and wire it into the loop"
status: proposed
date: "2026-11-28"
deciders: []
area: [red]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0015 — Adopt Intentest's fact-intent DAG (Red knowledge graph → loop)

> **Status: proposed.** Per [CLAUDE.md](../../CLAUDE.md) rule 3 and the decision
> process, this records the decision points and recommends an option; it is **not
> ratified**. The implementation lands behind it as a specs-first OpenSpec change on
> a **draft** PR that stays unmerged until Dani ratifies this ADR and the benchmark
> (below) has run. The agent does not vote or merge on the team's behalf.

> **Builds on** the `red-knowledge-graph` change (the ARTEX-derived dual-graph: global
> asset graph + per-run exploration graph), its QA audit
> ([artex-qa-audit](../research/artex-qa-audit.md)), and the Intentest study
> ([deep-dive](../research/literature/intentest-deep-dive.md) ·
> [ARES mapping](../research/intentest-ares-mapping.md)). It does not change the verdict
> taxonomy, the confirmer, or scope enforcement (rules #1/#2 stand).

## Decision point

We have a complete, well-guarded knowledge-graph **data layer** (`src/ares/red/graph/`)
reimplemented clean-room from ARTEX. But **the running Red loop does not use it**: both
`CustomReActEngine` and `SdkReActEngine` feed the model the full transcript each round and
never touch the `Store` (`src/ares/red/engine.py`, `src/ares/red/sdk_engine.py`). That is
exactly the `context forgetting` / `intent drift` setup that Intentest
(arXiv:2609.07344) was built to fix by externalizing state onto a persistent
**fact-intent DAG**.

**Should ARES adopt the Intentest DAG, and how much of it?** Four sub-decisions below.

## Background: what the paper gives us, and where ARES stands

Intentest's core loop is `facts → intents → facts`: verified facts constrain which intents
may exist (front edges), and a verified intent writes a **new** fact (back edges, a belief
update). An intent may be written **only if** triggered by already-verified facts
(structural precondition validation) — the hard anti-hallucination / anti-injection layer.
A compact graph-derived digest, not the transcript, is fed back to the LLM. A separate
five-stage retrieval layer (offline MITRE-ATT&CK intent graph + embeddings + subgraph
isomorphism) adds tactical priors.

**What the RQ3 ablation actually shows (deep-dive §6.4):** removing the five-stage retrieval
left the **solved task set unchanged** and increased rounds (~33–48%) **on that benchmark**.
Crucially, the ablation kept the DAG *and* the scheduler together, so it shows retrieval is
(there) an efficiency layer — but it does **not** isolate memory from scheduling, and it does
**not** credit a grounding-specific anti-hallucination effect. We therefore treat the
structural core as a *plausible* solvability contributor to validate for ourselves, not an
established fact and not evidence that the DAG alone drives capability.

Two measured gaps in our code (see the mapping doc for file anchors):
- **No `intent → fact` back edge.** `EdgeRelation` is only `{spawns, derived_from, yields,
  proves}` — the belief-update that drives the whole cycle is absent.
- **No precondition.** `add_node(INTENT)` needs no justifying fact; `validate_edge`
  constrains only `derived_from`. An ungrounded (or injected) intent is currently legal.

## Sub-decisions, options, and recommendation

### DP1 — How much of Intentest to adopt

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **None** (keep flat transcript) | zero work | leaves the known context-forgetting failure in place; the graph we built stays unused | Rejected |
| **A. Tier-1 core only** — back edge (G1) + precondition (G2) + graph-in-loop digest (G3), **without** the 5-stage retrieval | small, well-contained; adopts the structural core Intentest argues drives *solvability* (its ablation does not isolate this); fits ARES's structural-guard ethos; benchmarkable as one clean change | does not get the efficiency priors yet | **Recommended** |
| **B. Full adoption** incl. offline MITRE intent graph + 5-stage retrieval (G4) | the efficiency priors too | large build (corpus curation + leakage control + embeddings + subgraph isomorphism); the ablation says this is efficiency-only; corpus provenance is its own clean-room/licence question | Deferred — revisit *after* benchmarking A |
| **C.** Multi-worker scheduler/leases/degradation (G5) | robustness at scale | ARES v1 is a single loop; out of scope | Deferred |

### DP2 — Representing the back edge

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **New `EdgeRelation` (e.g. `produces`/`observes`)**, parent=intent → child=fact; append-only (always a new fact) | explicit lineage "this intent discovered this fact"; keeps the DAG acyclic by construction (matches the paper); small change to `lineage.validate_edge` + `record_fact` | one more relation to maintain | **Recommended** |
| Reuse `derived_from` reversed | no new relation | overloads an existing, oppositely-directed relation; confuses `justifying_facts` traversal | Rejected |

### DP3 — Enforcing the precondition (the highest-value idea)

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **(a) At creation** — `open_intent(task_id, justified_by=[fact_ids])` writes node + front edges atomically, else raises | strongest guarantee: an ungrounded intent never exists | less room for a planner to "draft" before grounding | Recommend **(b)** over this, but viable |
| **(b) At authorization** — allow a drafted intent node, but block `open→running` unless ≥1 justifying fact exists | mirrors the paper's "recommender proposes (soft) / DAG authorises (hard)" split; lets a planner sketch | an ungrounded node can exist briefly (never executes) | **Recommended** |
| **Sub-point: do `inferred` facts qualify?** Recommend **no** — require ≥1 fact of confidence `observed` or state `origin`, or a `confirmed` finding. Keeps `inferred` facts as a concept but stops a chain of pure inference from self-authorizing execution (Intentest facts are all execution-verified). | preserves the anti-hallucination guarantee | slightly stricter than today | **Recommended** |

### DP4 — The context the loop feeds the model

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **Digest-only** — each round, build context from `graph_digest(task_id)` (open goal, active/origin facts = evidence chain, open/pending intents, active hints), à la Intentest's 3-block StripMeta template | smallest context; directly attacks context-forgetting | risks dropping useful very-recent detail | Recommend **hybrid** |
| **B. Hybrid** — the digest **plus** a bounded recent-transcript tail | keeps recent detail while externalizing long-horizon state | slightly larger context; a size cap to tune | **Recommended** (start here; ablate toward digest-only) |
| Transcript-only (today) | — | the problem we are fixing | Rejected |

## Evaluation criteria (to confirm with Dani)

1. Externalizes long-horizon state (the mechanism Intentest argues drives solvability); our own benchmark must test whether it helps ARES.
2. Strengthens, never weakens, rules #1 (scope) and #2 (confirmed = executed PoC).
3. Small, specs-first, testable change; the graph core stays I/O-light.
4. Benchmarkable end-to-end on a real containerized web target from Kali.

## Evidence

- The paper's RQ3 ablation (solvability vs efficiency split) — deep-dive §6.4.
- The measured code gaps (no back edge; no precondition) — mapping doc §1, §3, anchored to
  `types.py:53`, `lineage.py:42`, `store.py:250`.
- Where ARES already agrees with the paper (immutable facts; `origin` seed facts; `hint` =
  their expert-prompt channel; asset graph as a runtime attack graph) — mapping doc §2.

## Benchmark needed?

**Yes — and it is the point of this work.** Nothing in ARES has been run against a real,
containerized, web-based target yet. The Tier-1 core must be benchmarked end-to-end from a
Kali attacker container against a vulnerable web app, on a difficulty ladder, before this
ADR is ratified or its PR merged. The ladder/metrics are being written up in
[benchmark-strategy](../research/benchmark-strategy.md) (in progress) and must align with
[EVALUATION.md](../EVALUATION.md) and [red-agent-benchmarks](../research/red-agent-benchmarks.md).
Primary signal: confirmed-PoC success rate and rounds-to-success on increasingly hard targets.
**Caveat:** the current A/B compares the transcript-only engine with the graph-backed engine,
which differ in **both** loop and memory — so it compares configurations, it does not isolate
the DAG. A clean ablation would hold the loop fixed and toggle only the digest; and "rounds"
here is total trajectory steps, not steps-to-first-confirmation.

## Decision (proposed)

**Adopt Tier-1 (DP1-A): G1 back edge + G2 precondition + G3 graph-in-loop hybrid digest**,
with DP2 (new relation), DP3-(b) authorization-time enforcement excluding `inferred`-only
grounding, and DP4-B (hybrid). **Defer** the five-stage retrieval (G4) and multi-worker
scheduling (G5) pending the benchmark. **Keep** ARES's stricter finding/verdict/confirmer
discipline (the paper has none). Awaiting Dani's ratification.

## Consequences

- A new `EdgeRelation`, a grounded-intent API, and a `graph_digest` builder are added to the
  graph package; the engine is changed to persist facts/intents/findings during the run and
  to assemble context from the digest. This lands as its **own OpenSpec change** (specs-first)
  and its **own draft PR**, stacked on the `red-knowledge-graph` work — not an ad-hoc rewrite.
- The draft PR **stays unmerged** until this ADR is ratified and the benchmark has run
  (decision-log rule: PRs depending on a `proposed` decision stay unmerged).
- An issue should be filed to track the change and linked back here (`issues:` above).
- **Revisit if:** the end-to-end benchmark shows the digest does not help on ARES-like web
  targets, or the precondition proves too strict for real recon flows.

## Links

- Paper deep-dive: [intentest-deep-dive](../research/literature/intentest-deep-dive.md)
- ARES mapping: [intentest-ares-mapping](../research/intentest-ares-mapping.md)
- ARTEX QA audit: [artex-qa-audit](../research/artex-qa-audit.md)
- Benchmark strategy: [benchmark-strategy](../research/benchmark-strategy.md) (in progress)
- Related: [ADR-0014 SDK loop](0014-red-loop-substrate-sdk.md) · [ADR-0012 Red execution environment](0012-red-execution-environment.md) · [ADR-0011 iterative loop](0011-iterative-adversarial-loop.md)
- Process: [DECISION_PROCESS.md](../DECISION_PROCESS.md) · Log: [DECISIONS.md](../DECISIONS.md)
