# Design

> The *decision* and its evaluated alternatives live in
> [ADR-0015](../../../docs/decisions/0015-intentest-fact-intent-dag.md) (status `proposed`).
> This file records the implementation-level design that follows from it. It does not
> re-open the decision; it makes the chosen options concrete.

## Chosen options (from ADR-0015)

- **DP1-A** Tier-1 only: back edge + precondition + graph-in-loop digest. Defer the
  five-stage retrieval (G4) and multi-worker scheduling (G5).
- **DP2** Back edge = a new `EdgeRelation`, parent `intent` → child `fact`, append-only.
- **DP3-(b)** Precondition enforced at **authorization** (the `open → running` transition),
  not at node creation — a planner may draft an intent, but it cannot *run* ungrounded.
  `inferred`-only grounding does **not** authorize.
- **DP4-B** Hybrid context: graph digest + a bounded recent-transcript tail.

## D1 — The back edge (`produces`)

Add `EdgeRelation.PRODUCES = "produces"`. Extend `lineage.validate_edge`: for `produces`,
reject unless `parent_kind is INTENT and child_kind is FACT`. Add a convenience on `Store`
(e.g. `record_fact(..., produced_by=<intent_id>)`) that records the fact and draws the
`produces` edge in one transaction. Acyclicity: `record_fact` always creates a *new* fact
row, and the only intent→fact edge is `produces` to that new row, so no cycle can form.
This mirrors Intentest's immutable-fact + always-forward-append construction (deep-dive
§2.4) without a runtime cycle check.

## D2 — The precondition (authorization gate)

A pure predicate `is_grounded(store, intent_id) -> bool`: true iff the intent has ≥1
incoming `derived_from` edge from a `fact` whose `confidence == observed` or `state ==
origin`, or from a `finding` whose verdict is `confirmed`. The gate hooks into the
`intent` `open → running` transition inside `Store.set_state` (the single place that moves
a node to `running`): if the target is `running` for an `intent` and `not is_grounded(...)`,
raise an `UngroundedIntent` error (a subclass of `IllegalTransition` or `FindingDiscipline`,
TBD in code) and leave the node unchanged. Other transitions are unaffected. This keeps the
"recommender proposes / graph authorizes" split: creating an intent is free; *running* it is
gated. The gate is graph-level only; it does not touch `GuardedRunner` (tool-level scope
stays the sole authority for what executes against the network).

## D3 — `graph_digest(task_id)`

A read-only builder returning a small, fixed-shape string (the ARES analogue of Intentest's
three-block StripMeta template, deep-dive §3.6):

1. **Goal** — the run's open `goal` label.
2. **Verified facts** — `observed`/`origin` facts (the evidence chain), newest first, capped.
3. **Open/pending intents** — intents in `open`/`running`, with their justifying facts.
4. **Active hints** — `hint` nodes in `active`.

It emits no raw similarity scores or internal metadata (StripMeta discipline). Size is
capped (a fact/intent budget) so the digest stays small as the graph grows.

## D4 — Engine integration (hybrid context)

The `SdkReActEngine` is the integration point (ADR-0014 made it the substrate). Minimal,
reversible shape:
- Open a per-run `Store` (temp file by default; path configurable for inspection).
- Seed an `origin` fact from the target briefing and the run `goal`.
- On each `run_command` observation, record a `fact` (observed, with the command as
  evidence) via the tool body; when the model's reasoning proposes a probe, record an
  `intent` grounded in the facts it cites and authorize it before executing.
- On `emit_finding`, keep the existing confirmer path and also `record_finding` to the graph.
- Build each round's user-turn context from `graph_digest(task_id)` + the last *k* transcript
  steps (hybrid), instead of the whole `messages` list.

The `CustomReActEngine` baseline is left transcript-only on purpose, so an A/B (graph vs no
graph) is available for the benchmark ADR-0015 requires.

## D5 — Configurable in-scope target

`targets.py` gains a generic `start_target(config)` / a Juice-Shop target descriptor beside
`start_lab001`, and `cli.py run-red` accepts a target name that resolves to it. The target's
host must be on the allowlist or the first scoped command is refused (unchanged). Pointing at
a lab-network address requires an RoE §7 allowlist change (PR + maintainer approval) — the
harness docs say so; the code adds no bypass.

## Alternatives considered

Recorded in full in [ADR-0015](../../../docs/decisions/0015-intentest-fact-intent-dag.md)
(DP1-DP4 tables). In brief: enforce the precondition at *creation* instead of authorization
(rejected — less room for a planner to draft); reuse `derived_from` reversed for the back
edge (rejected — overloads an oppositely-directed relation); digest-only context (deferred —
start hybrid, ablate toward digest-only); full paper adoption incl. retrieval (deferred to
v2 per the ablation).

## Risks

- **Over-strict precondition** could block legitimate recon-driven intents; mitigated by
  gating at authorization (drafts allowed) and by benchmarking before merge.
- **Digest drops useful recent detail** — mitigated by the hybrid tail; size/cadence to tune
  against the benchmark.
- **Engine churn** — contained behind the `RedEngine` seam; the baseline engine is untouched.
