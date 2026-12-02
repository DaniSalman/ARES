# Proposal

> **v2 change (labeled v2 stretch work), on branch `red/v2`.** This change is the first runnable
> v2 Red engine. It covers roadmap tasks T6.1–T6.2, T7.1–T7.2, T8.1–T8.2, T9.1 (plus the stall
> bound from T9.2, as an ARES adaptation), T10.1, T12.1–T12.2 and T14.1, in their single-worker
> form. T7.3 (planner events and to-dos) and the rest of T9.2 are not included. The user asked for v2 end to end. It builds
> on `add-v2-hotcold-core` and `add-v2-cold-grouping`.

## Why

v2 replaces the single v1 ReAct loop with an ARTEX-style **planner and worker** split:

- The planner decides **what** to investigate. It reads a bounded overview of the knowledge
  graph and creates grounded intents that name their supporting fact ids.
- A worker carries out **one** intent at a time. It makes many requests under that intent,
  records its conclusions as facts produced by the intent, and submits findings through the
  independent confirmer.

Cold branches of the graph are folded into persistent summaries. Their evidence stays intact and
can still be retrieved by id. Until this change, none of that could run.

## What Changes

- **Graph schema (T7.1):**
  - a `summary` node kind with states `active` and `superseded`;
  - a `covers` relation (summary → intent or fact);
  - a per-node `content_version` and `cold_since_round`;
  - a per-run round counter;
  - an `action_records` table, holding one row per worker action with its run, intent,
    sequence, tool, redacted summary and status.

  Old graph databases migrate in place, idempotently. v1 behavior and its digest are unchanged.
- **Intent lifecycle (T7.2):**
  - Intents are created only by the planner, with `parent_ids`. Each parent must be an observed
    or origin fact, or a confirmed finding, from the same run; otherwise creation is refused.
  - A worker claims an intent with a conditional open → running update.
  - Terminal causes map as follows: the worker finished → `done`; the turn budget ran out →
    `exhausted`; an infrastructure error → `blocked`; the planner stopped it → `stopped`.
  - An infrastructure failure never records a negative fact.
- **Overview and retrieval (T6.1, T6.2, MR7):**
  - The planner sees a reference-faithful overview: goals, open intents (30, by priority),
    running intents, recently settled intents (12), findings with system verdicts (10), the
    newest 20 unhidden facts, and active summaries (15).
  - Intent lineage is shown as parent ids and yield ids.
  - Lookup tools fetch any node, a summary's members, and an intent's worker actions by id.
  - No lineage-based inlining (D-S3-1).
- **Worker (T8.1, T8.2):**
  - An Agents SDK session per intent, on the existing LiteLLM seam.
  - Tools: intent context, `http_request`, `run_command`, `record_fact`, `emit_finding`,
    `list_findings`.
  - It reuses the v1 scope-guarded action bodies and the v1 confirmer path **unchanged**.
  - An `observed` fact must quote this intent's recorded output verbatim.
  - A thinking-only nudge is capped at 2.
- **Planner (T9.1, T9.2):** an Agents SDK session per round, with the overview, the lookup tools,
  `add_intent` (batch, ≤ 4 per round as a prompt rule, the same as the reference), `goal_met`
  (requires a confirmed finding id) and `finish`.
- **Summaries (T12.1, T12.2, MR5, MR6):**
  - Each round: stamp cold nodes; when ≥ 20 uncovered nodes are eligible, fold new blocks
    (minor); when ≥ 8 summaries are active, reconcile everything by signature (major).
  - Summary text comes from a model call over the members' evidence, treated as untrusted data.
  - A summarizer failure leaves the graph unchanged.
  - A member is hidden only while it is covered **and** cold.
  - A summary never grounds an intent.
- **Engine and CLI (T10.1, T14.1):** a `PlannerRedEngine` behind `RedEngine`, and
  `ares run-red --engine planner`.
  - The run alternates planner rounds and single-worker intent runs, with a worker-turn budget
    taken from `max_steps`.
  - It stops on `goal_met`, `finish`, budget, a round cap, or two empty rounds (stall).
  - The `react` and `sdk` engines are unchanged.

## Capabilities

### New Capabilities
- `red-planner-engine`: the v2 planner and worker Red engine, the intent lifecycle, the worker
  action records, and the CLI selection.

### Modified Capabilities
- `red-graph-memory` (introduced by `add-v2-hotcold-core`; ADDED requirements): persistent
  summaries, `covers`, summary maintenance, hidden-member rendering, revival, and the planner
  overview.

## Impact

- **New:**
  - `src/ares/red/planner/{store_v2,actions,overview,summaries,worker,planner}.py`;
  - `src/ares/red/planner_engine.py`;
  - tests.
- **Modified:**
  - `src/ares/red/graph/{types,states,lineage,store}.py`: additive only, with a migration;
  - `src/ares/cli.py`: one new engine choice.
- **Not modified:** `sdk_engine.py`, `engine.py`, `confirm.py`, `http_tool.py`, `targets.py`.
- **Scope allowlist:** unchanged. Every target-touching worker tool goes through the existing
  `GuardedRunner` and `ScopeGuard` checks before any socket opens, and the planner has no
  target-touching tools. Both prompts restate authorization and scope at the top.
- **Not implemented here:** the user's Q13 choice of run-time scope widening. It is blocked
  until the team amends RoE §7 and AGENTS.md.

## Out of scope (later v2 changes)

- Planner and worker **session compaction and resumption** (T11). These need the Norma pin
  (T1.2b). Until then each planner round and each worker intent starts a fresh session. Durable
  state lives in the graph and the action records.
- The worker pool, debounce, heartbeat, kill and steer, and deadline settlement (T13). This
  change runs a single worker, synchronously.
- BaaRai-only extras (claim tokens and TTL, `not_before`, the paused-intents block, hierarchical
  budgets) pending Q12.
- ADR-0020's preflight and strict identity resolution. That work is unfinished and currently
  fails four v1 tests. v2 uses the committed v1 bodies through one adapter, which can be swapped
  once ADR-0020 lands.
