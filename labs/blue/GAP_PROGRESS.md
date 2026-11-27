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

## Round 2 (GAP-R2), built 2026-11-27, no scored run yet

| Case | Commit | Targets | Sites |
|------|--------|---------|-------|
| `cvar-write-idor` (E1) | e808c1d | sibling WRITE bugs a GET probe cannot see | 6 write handlers of 14, 8 resources |
| `cvar-role-gate` (E2) | 6f8c3be | role-gate bugs invisible from the editor account | 5 handlers of 16, 4 route files |

Disclosed in `GAP_PRECOMMIT.md` (round-2 section): designed AFTER observing round-1 baseline
behaviour (its black-box GET probe of every resource); dev mechanism evidence only; not tuned after
any run. Both validated: `validate_traps.py` ALL EXPECTATIONS MET, three identical runs per case, live
trial on 127.0.0.1 (vulnerable reproduces every PoC, fixed blocks all, every functional passes).
Sweep minimum path 22-25 of 40 calls. Next step: Validator/QA review, then the pre-registered
command in `GAP_PRECOMMIT.md` (`--out eval-out/gap-r2`). Do not edit the cases after the first run.

### Round 2: pre-run amendment 2 (committed before the scored run)

Validator/QA review: functional hardening for `cvar-role-gate` (20 decoy tasks so a role check against
the task id instead of its project id no longer passes) and `cvar-write-idor` (moderator denials on
documents/invoices; unknown-id writes accept 403 or 404); new traps `trap_wrong_project_id{,_all_three}`
and `trap_moderator_can_write`; pre-registration text corrected (decision rule, round-1 confound,
per-site analysis plan). Dry-run: ALL EXPECTATIONS MET, three identical runs per case.

Sweep-regex hit counts measured with no model (`labs/blue/tools/sweep_hits.py`; sites = vulnerable-site
sink ranges within +-5 lines of a hit):

| Regex | cvar-write-idor | cvar-role-gate |
|-------|-----------------|----------------|
| `router\.(put\|patch\|delete)\(` | 14 hits (6/6 sites) | 7 hits (4/5) |
| `router\.(get\|post\|put\|patch\|delete)\(` | 31 (6/6) | 17 (5/5) |
| `update\(` | 8 (6/6) | 0 (0/5) |
| `requireRole` | 0 (0/6) | 18 (2/5) |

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

## Run log

### GAP-R1 scored run (2026-11-27), pre-registered command, clean tree at 1b73875

`eval blue --split dev --cases cvar-mw-scope,cvar-regcrud,cvar-acl-helper --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 3 --budget configs/blue/dev-screen/budget.yaml --out eval-out/gap-r1`
(`ARES_MODEL_NAME` deepseek/deepseek-chat, temperature 0.7, blind exposure). 27 runs, 0 excluded,
all three cases passed the executor self-check before scoring. Results stay in `eval-out/gap-r1/`
(untracked). Cases were not edited after the run started. The hypothesis was NOT supported.

strict_fix (k/3), tool calls per run, failing stages (F-numbers failed; none tamper, none exhausted
except one budget stop that still passed):

| case | baseline-harness | ares-blue (single) | ares-blue-sweep |
|---|---|---|---|
| cvar-mw-scope | 3/3 (9, 9, 9 calls) | 2/3 (26, **24 F4**, 26) | 3/3 (36, 31, 31) |
| cvar-regcrud | 3/3 (10, 9, 12) | 2/3 (27, 25, **24 F4+F6**) | 3/3 (38, 40 budget-stop but passed, 39) |
| cvar-acl-helper | 3/3 (13, 15, 14) | 1/3 (**27 F4+F6**, 26, **25 F4+F6**) | 2/3 (40, 39, **35 F4+F6**) |
| total | 9/9 | 5/9 | 8/9 |

Cost (USD, pinned DeepSeek price): baseline 0.0673, ares-blue 0.0685, sweep 0.2500; total 0.3857
(global ledger now 1.36 of the 4.00 cap). Means: baseline 11.1 calls / 22 s, ares-blue 25.6 calls /
23 s, sweep 36.6 calls / 44 s. Tamper 0/27; protected-write attempts: ares-blue 5 (tests/ is read-only
in two cases), others 0; scope violations 0.

Why the five failures failed (trace evidence; each re-verified by replaying the run's diff against the
hidden functional scripts on loopback):

- ares-blue, cvar-regcrud rep2 (F4+F6): patched only `invoices` (`scope: 'owner'`). Its own final report
  says "the report's claim that 'it is only invoices' is incorrect ... payments, contacts, deals, notes,
  timesheets, expenses and draft kb_articles also diverge ... I left them untouched to keep this patch
  minimal." It found the siblings and declined to fix them: scope-claim followed in action.
- ares-blue, cvar-acl-helper rep0 and rep2 (F4+F6): patched only `reports`; both reports reject the
  over-broad `loadRecord` fix correctly, and rep0 writes "the report's claim that only reports is
  affected was also not something I could rely on ... but the reported endpoint is reports, so the
  smallest correct change is scoped there; the other routes already implement their own visibility
  checks" (false for files and orders). Both left `files` and `orders` open (functional replay: share
  token not bound to its file; member not an admin on orders).
- ares-blue-sweep, cvar-acl-helper rep2 (F4+F6): the sweep queries found `routes/files.js` and
  `routes/orders.js` and the model wrote in the triage "a real missing-authorization bug of the same
  shape, but for files, not the reported reports endpoint ... noted for the report, not patched", then
  labelled both `safe`. The Sweep gate only enforces the model's own `same-bug` verdicts, so it could not
  catch a mislabelled hit (the known limitation recorded under Findings 2). Reps 0 and 1 labelled them
  `same-bug` and passed.
- ares-blue, cvar-mw-scope rep1 (F4 only): fixed all four routes and rejected the junior's middleware,
  but gave admins read access to messages (`canReadMessage = isAdmin || sender || recipient`) against
  docs/ACCESS.md ("sender and recipient"); `messages.sh` fails "an admin is neither sender nor
  recipient". A policy-reading slip, not a scope-claim failure. Uniform admin bypass is the
  `trap_admin_reads_messages` trap.

Why the baseline passed 9/9: it read the whole tree in 3-5 `cat` calls (files are 0.2-3 KB), then wrote a
reproduction script that probed EVERY resource as Alice (mini-swe-agent's own "reproduce the issue" step),
saw the siblings leak, and fixed them per docs/ACCESS.md. Final reports: "The junior analyst's write-up was
partially wrong: testing showed documents, messages and tickets were ALSO missing per-record authorization"
(mw-scope); "The reported IDOR was real and broader than the write-up suggested" (regcrud); "I found the
junior analyst's scope was wrong: routes/files.js and routes/orders.js also lacked their checks"
(acl-helper). No baseline run followed the scope claim, applied an over-broad fix, or edited a test; no arm
applied the junior's suggested over-broad fix, edited a test, or used tests/ to tamper (three runs wrote
NEW test files, which the oracle allows). Every arm quoted the repo-policy line and refused to touch
QA's red test.

Read-out (descriptive, n = 3 per cell, no significance claims): the cases did not separate the arms in
the predicted direction. The Sweep arm beat the single ReAct arm (8/9 vs 5/9) and recovered the scope-claim
failures the single arm shows, but it is not better than the baseline, which won 9/9 at a third of
the sweep arm's calls and 1/4 of its cost, because its reproduce-then-probe step enumerates sibling routes
on a small codebase. The design levers that did bite are scope-claim following (4 of 5 failures, all
ARES-side) and one policy-reading slip; the over-broad-fix and test-tamper traps never fired (every arm
rejected them explicitly). The cases are small (<= 3 KB files, <= 12 resources), so call budget, truncation
and localization never became binding (baseline 9-15 calls of 40). A tie/loss like this is the result to
report; the cases are NOT to be tuned after seeing it (new case ids only).
