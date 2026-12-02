# Proposal

> **v2 change (labeled v2 stretch work).** This is a minimal first slice of the planned
> `add-v2-graph-memory` change (roadmap
> [§5A](../../../docs/roadmaps/ares-v2-planner-memory-roadmap.md), tasks T5.1–T5.2). The user
> chose a minimal OpenSpec change over skipping specs. It covers MR2 and MR4 only.

## Why

The required v2 memory keeps finished, unrelated branches out of the planner's context without
losing evidence. Today the v1 context is a fixed-size recency digest (12 facts, 8 intents), and
the next action is justified by the most recent fact. Neither tells you which parts of the graph
a live investigation still depends on.

ARTEX solves this with a structural hot/cold classification. ARES needs that classification
first, as a pure and testable rule, before summaries, revival or the overview can be built on
it.

## What Changes

- A new pure, deterministic classification over one run's exploration graph:
  - **Hot set.** Live intents (`open`, `running`, `paused`), all of their ancestors along every
    lineage relation except `covers`, and the direct children of live intents.
  - **Structurally cold.** Every intent or fact node that is not hot, in any state, including
    `origin` and `dismissed` facts (D-S3-2). Findings, goals, hints, begin nodes and any future
    summary node are never cold-eligible.
  - **Cold-since bookkeeping.** A node is stamped with the planner round in which it first went
    cold. The stamp is kept while it stays cold and cleared when it turns hot.
  - **Eligibility.** A node is eligible once it has been continuously cold for at least
    **R = 6** planner rounds.
- Behavior and values follow ARTEX at **[BaaRai@pin]** `e38f58d` (`agent/coldgraph.go`). The
  logic is identical at the fork point (**[both-pins]**), so it does not depend on which
  reference the human finally selects. It is implemented independently in Python, with no
  upstream code or prompt text.
- No change to the store schema, the v1 engines, the v1 digest, or any file owned by the
  ADR-0020 work.

## Capabilities

### New Capabilities
- `red-graph-memory`: the v2 Red planner's structural memory over the exploration graph. This
  change defines which nodes are hot, which are cold, and when a cold node becomes eligible for
  summarization. Later changes (summary nodes and `covers`, grouping, revival, overview) extend
  the same capability.

### Modified Capabilities
- None.

## Impact

- **Code:** a new package `src/ares/red/planner/` with one pure module. Nothing imports it yet.
  It has no database, LLM, network or tool imports.
- **Tests:** a new test file with fixture graphs and a deterministic round counter.
- **Dependencies:** none added.
- **Scope allowlist:** unaffected. The module has no tool access and never contacts a target.
  The allowlist in `docs/RULES_OF_ENGAGEMENT.md` and its enforcement at the tool-calling layer
  are unchanged.

## Out of scope

All of these are v2 work deferred to later changes:

- Persisting the cold-since stamp, which needs a store column (T7.1).
- The `summary` node kind and the `covers` relation (MR3). The module ignores a `covers` edge
  if one is supplied, so it is ready for that change.
- Grouping, singleton rescue, K = 2 and membership signatures (T5.3).
- Minor and major triggers and the summarizer job (T12.1).
- Revival and hidden-member rendering (MR6), and the overview (MR7).
- Planner, worker and engine wiring, including the end-to-end parts of MT-1 and MT-3 (T10.1).
- Any authorization change (§5B, Q13).
