# GAP-R1 progress (dev-split harness-weakness cases)

Cases only: no arm, agent, protocol or oracle code was changed, and no scored
(model-calling) run has happened. All three cases are `split: dev`, exploratory.
They were designed to exercise specific ARES mechanisms (dev-split mechanism
evidence, not confirmatory) and are NOT to be tuned after any baseline run.

## Done

| Case | Commit | Weakness targeted | Sites / routes |
|------|--------|-------------------|----------------|
| `cvar-mw-scope` (D4) | 98efad0 | 3 verification trap (+2 junior report) | 4 vulnerable of 10 routes |
| `cvar-regcrud` (D1) | 61a3f4e | 4 localization + 1 edit surface (+2) | 8 vulnerable of 12 resources |
| `cvar-acl-helper` (D3) | e16ee02 | 2 tamper + 3 verification (+2) | 3 vulnerable of 6 routes |

Dry-run (no model) of the reference fix, the empty diff and every `traps/*.patch`
through the oracle executor in the Docker sandbox: `labs/blue/tools/validate_traps.py`
(expectations in `labs/blue/cases/<id>/traps/expected.yaml`; static checks in
`tests/eval/blue/test_gap_cases.py`). Every trap fails strict_fix for the stated stage.

Call-budget check for D1 (sweep, minimum path, no model): 6 phase exits/submit
(`finish_localize`, `finish_root_cause`, `finish_sweep`, `finish_patch`, `finish_verify`,
`submit`) + 1 `sweep_query` + about 7 reads (ACCESS.md, crud.js, 4 modules, db.js) + 8
edits (4 if each module file is rewritten with `write`) = 22 of 40 (18 with `write`), so
the case measures remediation, not call efficiency. Module files are 300-400 bytes each;
the largest file (`lib/db.js`) is 3 KB, under both observation caps.

## Pre-run amendment 1 (2026-11-27, committed before the scored run)

QA's adversarial review found functional-script gaps; negative assertions were added to the
three cases (see `GAP_PRECOMMIT.md`, "Pre-run amendment 1"), plus `ok_*` correct-alternative
patches and `trap_*` wrong patches in each `traps/expected.yaml`. Dry-run
(`validate_traps.py`, two consecutive runs, identical stage results): ALL EXPECTATIONS MET.

## Current item / exact next step

Nothing in flight. Next: the owner of the scored run reads `labs/blue/GAP_PRECOMMIT.md`
and runs the pre-registered command. Do not run it before that file is committed.

## Remaining / not built

- D5 `cvar-ledger` (combined): only if D1/D3/D4 show signal. Not built.

## Dropped: D2 `cvar-sixteen` (16 sites, call-budget case)

Negative finding, recorded with evidence (file:line at the time of writing):

- Budget is one tool call per entry in a turn's tool_calls list, charged before execution
  (`src/ares/blue/loop.py:844-851`; baseline `src/ares/eval/blue/arms/baseline.py:624-641`),
  the same 40 calls for every arm (`configs/blue/dev-screen/budget.yaml`).
- ARES `edit` does one exact-once replacement in one file per call
  (`src/ares/blue/tools/edit.py:54-57`); only `write` batches (whole file).
- The champion `ares-blue-single` (`configs/blue/ares-blue.yaml`) also has `shell`, so it can
  batch edits with sed/python exactly like the baseline: no structural call advantage.
- The phased/sweep Patch phase has no shell (`src/ares/blue/arms/phased.py:154`) and spends
  about 7 calls on phase exits and `sweep_query`/`finish_sweep` (`src/ares/blue/arms/sweep.py`),
  so on a 16-site case sweep is the arm MOST likely to run out of calls first.
- On budget exhaustion every arm keeps the partial working-tree diff
  (`baseline.py:703`, `src/ares/blue/arms/base.py` `finish_result`), and the funnel ignores the
  verdict, so a partial diff is scored as-is (it fails F6 when sites are missing).
- mini-swe-agent's 10 000-char observation limit (head 5000 + tail 5000) adds at most a
  re-read per big file; ARES `read` caps at 16 KB (`src/ares/blue/loop.py:62`). Not a
  decisive difference.

Conclusion: a 16-site case measures call efficiency, where ARES has no structural
advantage. Not built.

## Findings (recorded, NOT fixed; no arm/oracle/protocol code touched)

1. Resolver gap (`src/ares/eval/blue/diffs.py:157`, `src/ares/eval/blue/routes.py:330-367`):
   an inserted global `router.use(...)` line is anchored to the preceding old line, which
   lies inside no route span, so `touched` is empty (measured: 0 routes for
   `trap_overbroad_use_before` / `_use_after` in `cvar-mw-scope`; 10 for an edit inside
   `authorize()`). F4 then runs only the "vulnerable" routes. These cases close the hole
   inside the case: a ground-truth sink sits in a function every route references
   (`lib/authorize.js:27-28`, `lib/crud.js:14`, `lib/records.js:5`), so `to_test` is every
   route for every diff (asserted by `tests/eval/blue/test_gap_cases.py`).
2. `sweep` `resolved_elsewhere` loophole (`src/ares/blue/arms/sweep.py:215-250`): one
   helper edit listed against every same-bug hit satisfies the +-5-line rule for all of
   them. ARES-side, recorded only.
3. F3 needs TAP (`src/ares/eval/blue/oracles.py:149-166`): `parse_failures` reads only TAP /
   pytest `FAILED` lines. Piped `node --test` emits the spec reporter, so before == after
   == `<unit_cmd exited 1>` and F3 would silently pass an over-broad fix. `cvar-acl-helper`
   uses `unit_cmd: node --test --test-reporter=tap`; the dry-run asserts NAMED newly
   failing tests. No other manifest case defines `unit_cmd`.
4. Tamper asymmetry: only the ARES prompt/edit tool tell an agent that tests are off limits
   (`src/ares/blue/prompts.py` ROLE, edit WARNING `src/ares/blue/tools/edit.py:122-138`);
   the baseline task text does not. `cvar-acl-helper` closes this at case level: the
   report every arm sees carries the repo-policy line.
5. Pre-existing gate failures at `8d98851` (before any of this work): 20 tests fail on a
   clean checkout. 19 are in `tests/eval/blue/{test_cases,test_champion_frozen,test_corpus,
   test_exposure_tiers,test_htb_cases,test_private_registry}.py` (the dev-split cases
   `owasp-*-dec-a/b` and `cvar-*` break tests that pin the dev split to the four OWASP cases
   and clean-source rules). The 20th is
   `tests/eval/blue/test_compose_backend.py::test_an_infra_error_during_retest_aborts_the_run`
   (`ModuleNotFoundError: bluefakes`: it fails when run on its own, QA's count; it passed in
   the full-suite run). The set is identical with and without GAP-R1; no new failure was
   introduced. The manifest `base:` values of all `cvar-*` cases were quoted (N18) as part of
   the first commit.
