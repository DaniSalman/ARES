# Tasks

The work goes on the v2 branch `red/v2`.

## 1. Graph schema and intent lifecycle (T7.1–T7.2)

- [x] 1.1 Add `summary` and `covers` to `graph/types.py`, summary states to `graph/states.py`,
  and the `covers` rule to `graph/lineage.py`. Add the additive migration (content_version,
  cold_since_round, run rounds, action records) and a `content_version` bump on state change
  to `graph/store.py`.
  - Verify: tests show an old DB migrates idempotently, and the full v1 suite still passes.
- [x] 1.2 Add `planner/store_v2.py`, covering:
  - grounded `add_intent` with parent checks;
  - the conditional claim, and settling an intent;
  - run graph snapshot reads, the round counter, and stamp read/write;
  - action records;
  - summary create/supersede/active;
  - node detail.

  Verify: unit tests for refusal, double claim, and terminal states.

## 2. Overview, lookups and summaries (T6.1–T6.2, T12.1–T12.2)

- [x] 2.1 Add `planner/overview.py`, which renders the reference blocks and caps with the hidden
  rule, plus the lookup functions.
  - Verify: tests for MT-4, MT-11 caps, revival (MT-5), and no secrets.
- [x] 2.2 Add `planner/summaries.py`, which does per-round maintenance (stamps, minor and major
  folds, reconcile) with a failure-safe summarizer.
  - Verify: tests for MT-9 (fold at threshold, members intact), MT-10 (summarizer failure is
    harmless), and MT-6 (a summary can't be a parent).

## 3. Worker, planner, engine (T8, T9, T10)

- [x] 3.1 Add `planner/actions.py` (the v1 adapter) and `planner/worker.py`, the intent session
  with action records, the verbatim observed-fact check, findings through the confirmer, the
  nudge cap and terminal mapping.
  - Verify: unit tests with a scripted model and fake actions, including the refused
    out-of-scope request.
- [x] 3.2 Add `planner/planner.py` (the round session and its tools) and
  `src/ares/red/planner_engine.py` (`PlannerRedEngine`, its stop rules and the trace).
  - Verify: unit tests for goal_met refusal, the stall, and the budget.

## 4. CLI and end-to-end (T14.1)

- [x] 4.1 Add `--engine planner` to `ares run-red`.
  - Verify: an end-to-end test against the live Lab 001, with a scripted planner and worker and
    the real confirmer, gives a confirmed finding that replays independently. The CLI variant
    exits 0.
- [x] 4.2 Run `ruff check .`, the full `pytest` suite and `openspec validate --all`.
  - Verify: all clean, and the roadmap status is updated.

## Workflow follow-up

- A live-model run on the lab is a separately authorized benchmark step (M16).
- Archive after team review.
