# Design

## Context

- See proposal.md for the motivation.
- This change reuses the value types from `add-v2-hotcold-core` (`Node`, `Edge`, `COVERS`).
- The reference behavior is at [BaaRai@pin] `agent/coldgraph.go:192-290` (grouping, anchors,
  signature) and `agent/compaction.go:192-243` (reconcile by signature). It is also
  [both-pins].
- The reference makes these choices:
  - Grouping runs over **all** eligible nodes, re-derived from the source graph each time
    ("re-compress from source").
  - Stale summaries are superseded **before** new ones are written, so a member is never covered
    by two active summaries.
  - That ordering belongs to the job (T12.1); here we only return the plan.

## Goals / Non-Goals

**Goals:** pure functions with fixture tests for every scenario in `specs/red-graph-memory`.

**Non-Goals:**
- Hashing performance.
- Persisting signatures or versions.
- The liveness recheck at commit time (T12.1).

## Decisions

### D1. Union-find over eligible ids, in two passes

- **Chosen:** a small disjoint-set structure with two passes, as the reference does.
  1. Join nodes along edges where both ends are eligible.
  2. Join leftover singletons that share a parent.
- **Alternative: a single breadth-first search (BFS) that includes sibling links.**
  - Con: it merges siblings into blocks of two or more, which the reference forbids.

### D2. Signature = SHA-256 over a canonical, sorted encoding

- **Chosen:** sort the member ids, encode each as `(id, version)`, do the same for the sorted
  anchors under a separate prefix, then hash with SHA-256 from `hashlib` and return hex.
  - The prefixes keep member and anchor pairs distinct.
  - A missing version counts as 0, as the reference treats it.
- **Alternative: Python `hash()` of a frozenset.**
  - Con: salted per process, so it isn't stable across runs. It can't be persisted.
- **Alternative: a plain tuple key.**
  - Pro: it would work in memory.
  - Con: it can't be stored compactly in a node payload the way the reference stores it.

### D3. Reconcile returns a plan and never acts

- **Chosen:** reconcile returns `(reuse, create, supersede)` as plain data.
- If two active summaries share one signature, which shouldn't happen, the first by id is
  reused and the other is superseded. That keeps each active summary in exactly one list.
- **Alternative: reconcile writes to the store directly.**
  - Con: it would couple this module to storage before T7.1.

### D4. Module location

- **Chosen:** `src/ares/red/planner/grouping.py`. It keeps `hotcold.py` focused on
  classification.
- **Alternative: add the functions to `hotcold.py`.**
  - Pro: one fewer file.
  - Con: it mixes two roadmap tasks in one module.

## Risks / Trade-offs

- **[Summary kind name]** → Summary parents are detected as `kind == "summary"`, matching the
  roadmap's lean name. T7.1 fixes the final name. If it changes, only one constant changes.
- **[Unused until T12.1]** → The module is pure and tested; the roadmap tracks its consumers.
