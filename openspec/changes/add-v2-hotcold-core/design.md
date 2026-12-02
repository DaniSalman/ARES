# Design

## Context

- See proposal.md (Why).
- The v1 graph has these pieces:
  - Lineage edges are stored as `(relation, parent_id, child_id)`, where the parent is the
    evidence or upstream node. This is the same direction as ARTEX's `Link(from, rel, to)`, so
    "ancestor" means the same thing in both
    ([qa-audit](../../../docs/research/artex-qa-audit.md), "Edge direction").
  - The node kinds are `begin`, `goal`, `intent`, `fact`, `finding` and `hint`
    (`src/ares/red/graph/types.py`).
  - The relations are `spawns`, `derived_from`, `yields`, `proves` and `produces`.
  - There is no `summary` kind and no `covers` relation yet (MR3, a later change).
- Behavior was read at [BaaRai@pin] `e38f58d`, `agent/coldgraph.go:41-190`. The same logic is
  [both-pins]. See
  [reference selection §2.5](../../../docs/research/artex-reference-selection.md).
- The ADR-0020 session is editing `sdk_engine.py`, `confirm.py`, `http_tool.py`, `targets.py`,
  `cli.py`, `findings.py` and `evidence.py`. This change touches none of them.

## Goals / Non-Goals

**Goals:**
- One pure module whose behavior matches the reference's hot-set, structural-cold, stamp and
  eligibility rules exactly, as specified in `specs/red-graph-memory/spec.md`.
- Fixture tests for MT-1 (fixture part), MT-2, MT-3 (fixture part), MT-7, the eligibility part
  of MT-12, and the per-relation `covers` fixture.

**Non-Goals:**
- Storage of stamps, round counting, a summarizer, rendering, or wiring into any engine.
- Performance work beyond linear graph walks. Graphs are per run and small.

## Decisions

### D1. Inputs are plain values, not a `Store`

- **Chosen:** the module takes plain values: node records (`id`, `kind`, `state`), edge records
  (`relation`, `parent_id`, `child_id`), previous stamps (`dict[int, int]`), the current round
  number and R. Kinds, states and relations are plain strings.
  - This keeps the module free of SQLite.
  - It lets a future `summary` kind or `covers` relation be passed in before the schema has
    them.
- **Alternative: read from `Store` directly.**
  - Pro: less glue code for callers.
  - Con: couples the module to the v1 schema and makes tests need a database. It also invites
    edits to `store.py`, which T7.1 owns.
- **Alternative: use the `NodeKind` / `EdgeRelation` enums only.**
  - Pro: type safety.
  - Con: `covers` and `summary` don't exist yet, so the ignore rule couldn't be tested.
  - Mitigation: accept `str`, and let `StrEnum` members pass through unchanged.

### D2. Stamp update returns the new mapping

- **Chosen:** return a new `cold_since` mapping. Callers that persist stamps can diff it
  against the old one.
- **Alternative: return a list of set/clear operations, as the reference does.**
  - Pro: maps directly onto targeted database writes.
  - Con: nothing persists stamps yet. A mapping is simpler to test and to reason about.
- Both forms carry the same information. T7.1 may add a diff helper if it wants operations.

### D3. Defaults match the reference, R is a parameter

- **Chosen:** R defaults to 6, with eligibility at `round - stamp >= R`.
- It stays a parameter so the benchmarks planned in roadmap §10 can vary it. Production
  callers use the default.
- **Alternative: a hard-coded constant.**
  - Pro: simpler.
  - Con: tests and benchmarks couldn't vary it.

### D4. A new `planner` package, separate from `graph`

- **Chosen:** put the module at `src/ares/red/planner/hotcold.py`.
  - `graph/` holds the v1 store, digest and lineage, and it must keep behaving exactly as it
    does now.
  - v2 planner memory lives beside it and only reads graph data.
- **Alternative: `src/ares/red/graph/hotcold.py`.**
  - Pro: closer to the data.
  - Con: blurs the boundary between v1 and v2, and it sits in the package the ADR-0020 and v1
    work changes most often.

### D5. Iterative walk, ignoring dangling edges

- **Chosen:** walk the graph iteratively, keeping a visited set. Ignore an edge whose endpoint
  is not among the supplied nodes, as the reference does.
  - The store already forbids cycles and cross-run edges.
  - Iterating guards against deep chains (no recursion limit) and against bad input.
- **Alternative: raise an error on dangling edges.**
  - Pro: stricter.
  - Con: diverges from the reference, and a caller may legitimately pass a filtered node set.

## Risks / Trade-offs

- **[The reference is not yet selected (T1.2)]** → The logic is identical in both pins.
  Provenance is labeled [BaaRai@pin] / [both-pins] and not called "original upstream". If the
  human selects differently, nothing changes for this slice.
- **[Unused code until wiring lands]** → It is small, pure and fully tested. Later changes
  (T5.3, T7.1, T12.1) consume it, and the roadmap tracks them.
- **[Folding origin removes it from the overview]** → This change only computes eligibility.
  Hiding comes later (MR6). The fact stays retrievable by id, and the authorization contract is
  supplied separately in every prompt (§5B). This is D-S3-2, a human decision.

## Migration Plan

None. The change is additive with no schema or behavior change. To roll back, delete the
package.
