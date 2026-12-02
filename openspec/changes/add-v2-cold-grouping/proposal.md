# Proposal

> **v2 change (labeled v2 stretch work), on branch `red/v2`.** This is roadmap task T5.3, the
> pure part of MR5. It builds on `add-v2-hotcold-core`.

## Why

Once nodes are eligible (cold for R rounds), the summarizer needs to know **which** eligible
nodes belong together in one summary. It also needs to know when an existing summary is still
current, so it can reuse it without calling a model again.

ARTEX decides both with deterministic rules: connectivity grouping, same-parent singleton
rescue, a minimum block size, external parents as anchors, and a content signature. ARES needs
those rules as pure, tested code before the summarizer job (T12.1) and the schema (T7.1) can
use them.

## What Changes

- **Grouping.** A pure function partitions a set of eligible nodes into blocks:
  1. Eligible nodes joined by any lineage edge except `covers` are put in the same block.
  2. Leftover single nodes that share a direct parent are joined. Parents that are summary
     nodes are skipped, and blocks of two or more are never reshuffled.
  3. Blocks smaller than **K = 2** are dropped.
- **Anchors.** Each block records its **anchors**: the direct parents of its members that are
  outside the block and are not summary nodes. Anchors give the summarizer context but are never
  members.
- **Signature.** Each block has a **signature** computed from its member ids and anchor ids and
  each one's content version. It does not depend on input order.
- **Reconcile.** A pure planning function compares the desired blocks with the active
  summaries' signatures and returns three lists:
  - **reuse:** the signature is unchanged, so no model call is needed;
  - **create:** the block is new or has changed;
  - **supersede:** an active summary that no longer matches any block.
- The behavior follows ARTEX as read at **[BaaRai@pin]** `e38f58d` (`agent/coldgraph.go:192-290`
  and `agent/compaction.go:192-243`). It is identical at the fork point (**[both-pins]**). The
  implementation is independent Python; no upstream code is copied.

## Capabilities

### New Capabilities
- None. This change extends `red-graph-memory`, which `add-v2-hotcold-core` introduces.

### Modified Capabilities
- `red-graph-memory`: adds grouping, anchors, signature and reconcile requirements. They are
  written as ADDED requirements because the capability's main spec doesn't exist until
  `add-v2-hotcold-core` is archived.

## Impact

- **Code:** a new module `src/ares/red/planner/grouping.py` and a new test file. No storage,
  model, network or tool imports. Nothing in v1 imports it.
- **Scope allowlist:** unaffected. This code has no tool access and never contacts a target.

## Out of scope (v2, later changes)

- The `summary` kind, `covers` edges and the `content_version` column (T7.1).
- The summarizer job: minor and major triggers, cooldown, the model call, and rechecking that
  members are still cold at commit time (T12.1).
- Revival and rendering (T12.2, T6.1).
