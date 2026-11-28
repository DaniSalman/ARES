# Proposal

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): benign, local work for ARES
> (EECE 503P, AUB). Everything the Red loop executes still targets ONLY the hosts in
> [docs/RULES_OF_ENGAGEMENT.md](../../../docs/RULES_OF_ENGAGEMENT.md), enforced
> structurally by `src/ares/scope` and `GuardedRunner`. This change does NOT weaken,
> bypass, or alter scope semantics, and honours rule #2: a vuln is "confirmed" only via
> an executed PoC with an observable side effect.

## Why

The `red-knowledge-graph` change built a complete, typed knowledge graph for the Red
agent, but **deliberately left it unused by the running loop** (its tasks.md names
"wiring the graph into the live Red loop" as the explicit follow-up). Today both
`CustomReActEngine` and `SdkReActEngine` (`src/ares/red/engine.py`,
`src/ares/red/sdk_engine.py`) feed the model the **full transcript** each round and never
touch the `Store`. That is exactly the `context forgetting` / `intent drift` failure mode
that the Intentest paper (arXiv:2609.07344) addresses by externalizing long-horizon state
onto a persistent **fact-intent DAG** — see [ADR-0015](../../../docs/decisions/0015-intentest-fact-intent-dag.md)
and the [mapping](../../../docs/research/intentest-ares-mapping.md).

ADR-0015's RQ3-ablation reading is the design driver: the DAG + its precondition decide
whether long-horizon runs *work* (solvability); the paper's expensive five-stage retrieval
only improves *efficiency*. So this change implements the **Tier-1 core** — the part that
delivers solvability — and defers the retrieval layer.

A second, practical need: nothing in ARES has been run end-to-end against a real
containerized web target yet. `ares run-red` only knows `lab001`. To benchmark on Kali
against the first rung of the ladder ([benchmark-strategy](../../../docs/research/benchmark-strategy.md)),
the loop must be pointable at a configured in-scope target.

## What Changes

- **Intent→fact back edge (G1).** Add a typed lineage relation from an `intent` to a
  `fact` it produced (the belief update that closes the `facts → intents → facts` cycle),
  with the parent constrained to `intent` and the child to `fact`. Facts stay append-only,
  so the graph remains acyclic by construction.
- **Grounded-intent precondition (G2).** An `intent` may be **authorized for execution**
  only if it is grounded in at least one *verified* fact (confidence `observed` or state
  `origin`) or a confirmed finding — an `inferred`-only chain cannot self-authorize. An
  ungrounded intent is rejected at authorization and stays unexecuted. This is a
  **structural anti-hallucination / anti-injection control**, complementary to (never a
  replacement for) `GuardedRunner` scope enforcement.
- **Loop externalizes state to the graph (G3a).** During a run the engine records its
  observations as `fact`s, its planned probes as grounded `intent`s, and its proven issues
  as `finding`s (findings only through the existing confirmer), so run state is durable and
  queryable, not transcript-only.
- **Loop feeds a graph digest (G3b).** Each round the engine assembles the model context
  from a compact `graph_digest` (goal, verified facts, open/pending intents, active hints)
  plus a **bounded recent-transcript tail**, instead of the unbounded full transcript.
- **Configurable in-scope target.** `ares run-red` gains the ability to target a configured
  containerized app (e.g. a local Juice Shop) in addition to `lab001`. The target is reached
  only when it is on the allowlist; **no new path bypasses the scope guard**.
- **Kali lab harness (supporting files, not runtime code).** A documented, pinned
  docker-based lab setup (isolated network + attacker container + target) and a run script,
  drawn from [benchmark-strategy](../../../docs/research/benchmark-strategy.md), so the flow
  can be exercised on Kali. Adding a lab address to the allowlist is a **RoE §7 change
  (PR + maintainer approval)** and is documented, not silently performed.

### Out of scope (future work, separate changes)

- **The five-stage intent retrieval + offline MITRE-ATT&CK intent graph (G4)** — the paper's
  efficiency layer; ADR-0015 defers it pending the end-to-end benchmark (v2).
- **Multi-worker scheduling, leases, load balancing, degradation recovery (G5)** — ARES v1 is
  a single loop (v2).
- **Changing the verdict taxonomy or the confirmer** — unchanged; ARES keeps its stricter
  finding discipline.
- **Actually ratifying ADR-0015 or merging this PR** — a human decides; the PR stays draft
  until ADR-0015 is `accepted` and the end-to-end benchmark has run.

## Capabilities

### New Capabilities
- `red-dag-loop`: the Red loop's use of the knowledge graph as working memory — the
  intent→fact back edge, the grounded-intent precondition, persisting run state to the graph,
  and feeding the model a graph digest instead of the raw transcript; plus a configurable
  in-scope target for end-to-end runs.

### Modified Capabilities
- `red-knowledge-graph` gains the back edge and the precondition (stated here as ADDED
  requirements on the new capability to avoid a cross-change MODIFIED before the base spec is
  synced; semantically they extend the graph).

## Impact

- **New/changed code:** a new `EdgeRelation` member + `lineage.validate_edge` rule and a
  back-edge helper on `Store`; a grounded-intent authorization check on `Store.set_state`
  (or a dedicated authorizer); a `graph_digest(task_id)` builder; engine changes so the loop
  reads/writes the `Store`; a configurable target path in `targets.py` / `cli.py`. Unit tests
  in the project's deterministic style (temp SQLite, fake model, fake confirmer — no network,
  no key). SQLite stays the only store; no new runtime dependency.
- **Scope:** untouched. `GuardedRunner` / `ScopeGuard` remain the sole authority for what may
  run; the precondition gates *intent authorization in the graph*, not tool access.
- **Decision vault:** gated by [ADR-0015](../../../docs/decisions/0015-intentest-fact-intent-dag.md)
  (status `proposed`); the PR stays **draft** until it is `accepted`, a teammate review lands
  (AGENTS.md §5), and the end-to-end benchmark has run.
