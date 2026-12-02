# Tasks

All tasks land on the dedicated v2 branch `red/v2`, based on `5957b77`. It does not target
`main` (user decision). Do not use the ADR-0020 branch. Touch only `src/ares/red/planner/` and
`tests/test_planner_hotcold.py`.

## 1. Hot set and structural cold (T5.1)

- [x] 1.1 Create `src/ares/red/planner/__init__.py` and `src/ares/red/planner/hotcold.py`.
  `hotcold.py` holds frozen node and edge value types and a `hot_set(nodes, edges)` function:
  live intents, plus ancestors along every relation except `covers`, plus live intents' direct
  children, skipping dangling edges. The module imports no database, model, network or tool
  modules.
  - Verify: `python -c "import ares.red.planner.hotcold"` succeeds, and a test confirms that
    importing the module does not import `sqlite3`, `ares.red.graph.store` or `litellm`.
- [x] 1.2 Add `structural_cold(nodes, hot)`: intent and fact nodes not in `hot`, in any state.
  Add tests in `tests/test_planner_hotcold.py` for:
  - the live and settled state scenarios;
  - each of the five relations carrying heat;
  - a `covers` edge carrying none;
  - direct children only (a grandchild is not heated);
  - finding, goal, hint, begin and summary never cold;
  - cold `origin` and `dismissed` facts;
  - the two-branch fixture (MT-1 fixture part);
  - the shared-dependency fixture (MT-7, hot part).

  Verify: `pytest tests/test_planner_hotcold.py` passes.

## 2. Stamps and eligibility (T5.2)

- [x] 2.1 Add `advance_cold_since(cold, previous, round_no)`, which stamps new cold nodes,
  keeps existing stamps and clears stamps on nodes that are no longer cold. Add
  `eligible(cold, cold_since, round_no, r=6)`, which tests `round_no - stamp >= r`. Add tests
  for:
  - no refresh while cold;
  - reheating clears the stamp;
  - not eligible at r + 5, eligible at r + 6 (MT-2);
  - re-cooling restarts the count;
  - a cold origin becoming eligible (MT-12, eligibility part);
  - determinism over repeated calls.

  Verify: `pytest tests/test_planner_hotcold.py` passes.
- [x] 2.2 Add a multi-round fixture driven by an explicit round counter:
  - branch A settles while branch B keeps spawning live intents for 6 or more rounds, and A
    becomes eligible (MT-3, fixture part);
  - the shared fact becomes eligible only R rounds after the last live dependent settles
    (MT-7, full).

  Verify: `pytest tests/test_planner_hotcold.py` passes.

## 3. Integration checks

- [x] 3.1 Run `ruff check .`, the full `pytest` suite and `openspec validate --all`. Verify
  they are all clean, and that no file outside `src/ares/red/planner/` and
  `tests/test_planner_hotcold.py` changed (`git diff --stat main...HEAD`).

## Workflow follow-up

- Update roadmap §5A/§11 status for MR2 and MR4 (pure parts) and T5.1–T5.2 after merge.
- Archive this change after team review. Later changes extend the `red-graph-memory`
  capability: T5.3 (grouping), T7.1 (schema and stamp storage), T12.x (summaries, revival).
