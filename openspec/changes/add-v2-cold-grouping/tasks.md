# Tasks

The work goes on the v2 branch `red/v2`. Touch only `src/ares/red/planner/grouping.py` and
`tests/test_planner_grouping.py`.

## 1. Grouping and anchors (T5.3)

- [x] 1.1 Add `src/ares/red/planner/grouping.py` with:
  - a frozen `Block(members, anchors)` holding sorted id tuples;
  - `group(eligible, nodes, edges, k=2)`, which does connectivity union, then same-parent
    singleton rescue (skipping summary parents), then drops blocks below K. Blocks come back
    sorted by smallest member, and the function computes anchors.

  The module may import only the standard library and `ares.red.planner.hotcold`.

  Add tests in `tests/test_planner_grouping.py` for:
  - a connected chain;
  - a hot node not joining two cold nodes;
  - flat leaves under a hot hub;
  - an existing block not being absorbed;
  - a lone node being dropped;
  - anchors being exactly the external non-summary parents;
  - `covers` edges never joining nodes;
  - output that doesn't depend on input order;
  - the module's allowed imports.

  Verify: `pytest tests/test_planner_grouping.py` passes.

## 2. Signature and reconcile

- [x] 2.1 Add `signature(block, versions)`, a SHA-256 over the canonical, sorted member and
  anchor `(id, version)` pairs, with a missing version counting as 0. Add
  `reconcile(blocks, versions, active)`, where `active` maps summary id to signature. It
  returns `(reuse, create, supersede)`. Add tests for:
  - the signature being stable under reordering;
  - the signature changing when a member or anchor version changes, or when a member or anchor
    is added;
  - an unchanged block being reused;
  - a changed block causing a supersede plus a create;
  - a duplicate active signature.

  Verify: `pytest tests/test_planner_grouping.py` passes.

## 3. Integration checks

- [x] 3.1 Run `ruff check .`, the full `pytest` suite and `openspec validate --all`. Verify
  they are clean, and that only the two files above plus this change folder changed.

## Workflow follow-up

- Archive after `add-v2-hotcold-core` is archived, so this change's ADDED requirements extend
  the main `red-graph-memory` spec.
