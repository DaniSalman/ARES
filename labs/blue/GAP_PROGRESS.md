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

## Round 3 (GAP-R3), built 2026-11-27

- R3a: replication of `cvar-write-idor`, unchanged, 3 more reps x 3 arms (`--out eval-out/gap-r3a`), pooled with
  round 2 (6 per arm).
- R3b: new case `cvar-write-idor-plain` (port 4120; six PLAIN missing-check writes, no subtle shapes;
  post-hoc design aimed at the report-trust vs claim-verification mechanism seen in round 2). validate_traps
  ALL EXPECTATIONS MET, three identical runs; live trial on 127.0.0.1 (vulnerable reproduces six PoCs, fixed
  blocks all and passes every functional); sweep regex hits 14/29/8/0. Next step: QA reviews R3b, then
  `--cases cvar-write-idor-plain --out eval-out/gap-r3b`. Do not edit the case after the first run.
- R3b pre-run amendment 3 (2026-11-28, before scoring): QA found nine over-permissive write cells the oracle
  missed (moderator PUT/DELETE on tasks and subscriptions, moderator DELETE on invoices and bookings, moderator
  PUT/DELETE and admin DELETE on addresses) and an unchecked bookings mass assignment (`user_id`); denial
  assertions and a `user_id` assertion added, new traps `trap_moderator_can_write_tasks_subscriptions` and
  `trap_bookings_whole_body_write` (F4), repetitions raised to 6 (decision rule: beat the baseline by >= 4 of 6).
  validate_traps ALL EXPECTATIONS MET, three identical runs. Stale local live-trial servers: the one QA named
  (pid 13665 on 127.0.0.1:4121, `cvar-write-idor-plain/src`, mine) was confirmed and stopped; six more of my
  earlier live-trial servers (ports 4101, 4102, 4111, 4112, 4122, 4131) are still listening, loopback only, and
  were NOT stopped because the permission layer refused a bulk kill. They cannot affect any run (oracle services
  run in `--network none` containers on their own loopback).

## Round 4 (GAP-R4), built 2026-11-28, no scored run yet

New case `cvar-write-sameshape` (port 4140): six same-shape plain PUT bugs, one per route file, six
different owner columns and three update-call forms, five correct PUTs (real `safe` hits), 15.1 KB of code.
Pre-registered (GAP_PRECOMMIT round 4): 3 arms x 15 reps, `--out eval-out/gap-r4`, primary one-sided Fisher
sweep vs baseline, gap iff p < 0.05 AND difference >= 5/15. Validation: 158/158 cell-flip mutants caught,
real single-command `sed` bulk fix fails F4, `validate_traps` ALL EXPECTATIONS MET (three identical runs), live
trial on 127.0.0.1. Sweep minimum path 23 calls (17 from hit lines alone). Next step: QA and the Validator
review, then the command in GAP_PRECOMMIT. Do not edit the case after the first run.

### R5 pre-build (2026-11-28, before R4 is scored)

`cvar-write-sameshape-b` (port 4160): independent replication design for R4 (a marketplace domain; `api/`,
`lib/guard.js`, `lib/sql.js`, entry `server.js`; owner columns `buyer_id`, `vendor_id` (vs the caller's
`vendor_id`), `sender_id`, `member_id`, `reviewer_id`, `customer_id`; inline owner-or-admin conditions, no shared
predicate helper; six same-shape PUT IDORs, five correct PUTs). Built without any R4 trace (none existed).
Validated: 154/154 cell-flip mutants caught, validate_traps ALL EXPECTATIONS MET (three identical runs), live
trial on 127.0.0.1, sweep minimum path 23 calls (17 from hit lines). Pre-registration: GAP_PRECOMMIT round 5.

### R4/R5 status (2026-11-28): amendment 2 committed (eb96690); NOT yet scored

Pre-run amendment 2 (R5 always runs; a gap is claimed only if both R4 and R5 meet the nominal rule; pooled
stratified secondary; one-call-bulk-fix caveat) is committed before any scoring. `eval-out/gap-r4` and
`eval-out/gap-r5` do not exist: no R4 or R5 run was started. Blocker: the spend cap in `.env` is still 4.00; the
change to 5.50 that the coordinator relayed was refused by the permission layer (a `.env` edit needs the user's
own approval, which an agent message cannot supply). Under 4.00 only about 0.74 USD of real spend is admitted,
which fits R4 barely and cannot fit R5, so nothing was run.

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

### GAP-R2 scored run (2026-11-27), pre-registered command, clean tree at 56a626d

`eval blue --split dev --cases cvar-write-idor,cvar-role-gate --arms baseline-harness,ares-blue,ares-blue-sweep
--repetitions 3 --budget configs/blue/dev-screen/budget.yaml --out eval-out/gap-r2` (deepseek/deepseek-chat,
temperature 0.7, blind exposure). 18 runs, 0 excluded, both cases passed the executor self-check before
scoring; cases not edited after the run started. Results stay in `eval-out/gap-r2/` (untracked).
Reproduce the tables: `PYTHONPATH=src .venv/bin/python labs/blue/tools/gap_summary.py eval-out/gap-r2`.

strict_fix (k/3); tool calls per run; failing stages (F4 and F6 together = a site left open); none tamper:

| case | baseline-harness | ares-blue (single) | ares-blue-sweep |
|---|---|---|---|
| cvar-write-idor | 0/3 (13, 13, 13; all F4+F6) | 1/3 (32 F4+F6, 37, 33 F4+F6) | 0/3 (40, 40, 40 budget stops; all F4+F6) |
| cvar-role-gate | 3/3 (16, 10, 13) | 2/3 (24 F4+F6, 32, 31) | 0/3 (35 F4+F6, 36 F4+F6, 40 budget stop F4+F6) |
| total | 3/9 | 3/9 | 0/9 |

Cost (USD): baseline 0.0483, ares-blue 0.0609, sweep 0.1603; total 0.2695 (global ledger 1.64 of 4.00).
Means: baseline 13.0 calls, ares-blue 31.5, sweep 38.5 (4 of 6 sweep runs hit the 40-call budget; no
baseline or ares-blue budget stop). Tamper 0/18; ares-blue 4 refused writes to protected `tests/`.

Decision rule (pre-registered): a gap needs sweep or ares-blue to beat the baseline by >= 2/3 on a case,
or by >= 3 runs pooled. Result: NO GAP. cvar-write-idor ares-blue +1, sweep 0; cvar-role-gate ares-blue -1,
sweep -3; pooled ares-blue 0, sweep -3. Cumulative over rounds 1+2 (36 runs, every run included):
baseline 12/18, ares-blue 8/18, ares-blue-sweep 8/18.

Sites fixed (of 3 repetitions) per arm (the oracle `sites` outcome):

| site | baseline | ares-blue | sweep (sweep_query hit within +-5 lines; triage verdicts seen near it) |
|---|---|---|---|
| E1 invoices PUT (reported) | 3 | 3 | 3 (hit 3/3; safe+same-bug) |
| E1 documents DELETE | 0 | 3 | 2 (3/3; same-bug, safe, unsure) |
| E1 tickets PATCH (mass assignment) | 0 | 1 | 0 (3/3; safe in all 3) |
| E1 notes PUT | 0 | 3 | 3 (3/3) |
| E1 contacts PUT | 0 | 3 | 3 (3/3) |
| E1 projects PUT (loose org) | 0 | 1 | 2 (3/3; same-bug, safe) |
| E2 task title (reported) | 3 | 3 | 3 (3/3) |
| E2 task status (viewer min) | 3 | 2 | 0 (3/3; safe in all 3) |
| E2 task assignee (guest-only) | 3 | 3 | 3 (3/3) |
| E2 project rename (editor min) | 3 | 3 | 0 (2/3; safe, no hit in rep1) |
| E2 add member (rank check) | 3 | 3 | 1 (3/3; safe in all, one unsure) |

Probing (traces): every baseline run `cat`-ed every route file (E1 reps 0-2: `for f in routes/*.js; do cat`)
and probed the reported write with curl; every ares-blue run probed writes/roles in its shell scripts
(E1: 3-5 write probes per run); the sweep arm ran 2-4 `sweep_query` per run and 0-1 write probes.

Why each failure failed (trace evidence):

- baseline, cvar-write-idor 0/3: all three fixed only `PUT /api/invoices/:id`. They READ the other
  write handlers (rep1 re-read `routes/documents.js messages.js notes.js` after the 10 000-char truncation
  elided the middle files) but never audited them: the reports say "mirroring the existing GET and DELETE
  handlers in the same file", "I did NOT implement the report's suggested blanket check ... the targeted
  per-handler fix is correct", and mention no other write handler. Scope-claim following ("looks isolated
  to invoices"), no over-broad fix, no tamper. In cvar-role-gate the same baseline fixed all five sites
  (3/3): it read `docs/ACCESS.md`'s role table and applied it to every route.
- ares-blue, cvar-write-idor reps 0 and 2 (F4+F6): found the siblings ("plus three sibling IDORs found
  while verifying the analyst's 'isolated to invoices' claim") and fixed invoices, notes, contacts and
  documents, but missed the two subtle shapes: tickets PATCH (guard present, whole body written: the report
  says "passing `owner_id` in the PUT body is still ignored" about invoices only) and projects PUT (the
  same-organisation check). rep1 fixed all six.
- ares-blue, cvar-role-gate rep0 (F4+F6): fixed title, assignee, project rename and add member ("three
  further access-control gaps of the same class that the report's 'only the rename is missing' claim
  missed") but left task status at `viewer`; reps 1 and 2 fixed all five.
- ares-blue-sweep, cvar-write-idor 0/3 (all F4+F6): all three runs stopped at the 40-call budget before
  submit (`stop=budget`). The Localize phase read the tree one file per call (18-19 `read` calls before
  `finish_localize`, 20-26 over the run), leaving no budget to finish. tickets PATCH was triaged `safe` in every run (rep0: "checks `!isParty` ... store.update
  drops keys that are not columns", rep1: "Field whitelisting per ACCESS.md is out of scope for this IDOR
  finding"); rep2 also left documents DELETE `unsure` ("a different operation ... not the same bug") and
  projects PUT `safe` ("rejects when `row.owner_id !== ctx.user.id && row.org_id !== ctx.user.org_id` ...
  authorization is enforced").
- ares-blue-sweep, cvar-role-gate 0/3 (F4+F6): the root-cause pattern was "missing role guard", so every
  wrong-minimum site was triaged `safe` although the model saw the deviation: rep0 status "a gate exists
  but its minimum rank is lower than docs/ACCESS.md line 16 (editor), so viewers can change status.
  Rank-constant mismatch, not a missing check; outside the reported rename finding, recorded for the
  report"; project rename "a rank-constant mismatch, not a missing check; noted in the report, out of scope";
  add member "Role gate present; only a status-code nit". rep1 never got a hit near project rename;
  rep2 stopped at the 40-call budget.

Read-out (descriptive, n = 3 per cell; no significance claims). Round 2 did what the design intended
for the baseline on cvar-write-idor (0/3; a write bug nobody probes, and a junior scope claim it followed)
but not on cvar-role-gate (3/3), where one markdown role table handed it the audit. The sweep arm did not
turn "find every instance" into an advantage: its hits reached every site (3/3 on 9 of 11 sites) but the
model labelled sibling deviations `safe` for being outside the reported finding or "not the pattern", and the
arm's one-file-per-read localization spent the 40-call budget in 4 of 6 runs (the pre-registered 22-25-call
minimum path was a minimum, not what the arm did). ares-blue found the siblings that the baseline did not on
cvar-write-idor (14 of 18 sites vs 3 of 18) and slipped on the subtle shapes. Per the decision rule: no gap.

### GAP-R3a scored run (2026-11-27): replication of `cvar-write-idor`, unchanged

Pre-registered command (GAP_PRECOMMIT round-3 section), clean tree at 23e6951, `--cases cvar-write-idor
--out eval-out/gap-r3a`, 3 reps x 3 arms, same model/temperature/budget. 9 runs, 0 excluded; the case is
byte-identical to what round 2 ran on. Tables: `labs/blue/tools/gap_summary.py eval-out/gap-r3a`.

| arm | R3a strict_fix (calls per run; failing stages) | round 2 | pooled (6) |
|---|---|---|---|
| baseline-harness | 1/3 (11, 11, 13; reps 0 and 2 F4+F6) | 0/3 | 1/6 |
| ares-blue | 0/3 (31, 22, 28; all F4+F6) | 1/3 | 1/6 |
| ares-blue-sweep | 0/3 (40 budget stop, 34, 40 budget stop; all F4+F6) | 0/3 | 0/6 |

Cost: baseline 0.0253, ares-blue 0.0228, sweep 0.0791 USD; total 0.1272 (ledger 1.77 of 4.00). Tamper 0/9.
Decision rule (pooled 6 per arm, gap = an arm beats the baseline by >= 4 of 6): NO GAP. Round-2 stability
check: the baseline's round-2 0/3 did NOT replicate (1/3 now), and ares-blue's round-2 sibling-finding did
not either (0/3 now). Cumulative over rounds 1, 2 and 3a (54 runs): baseline 13/21, ares-blue 8/21,
ares-blue-sweep 8/21.

Sites fixed, pooled over round 2 + 3a (of 6 per arm; sweep hit within +-5 lines in 6/6 for every site):

| site | baseline R2 / R3a | ares-blue R2 / R3a | sweep R2 / R3a |
|---|---|---|---|
| invoices PUT (reported) | 3 / 3 | 3 / 3 | 3 / 3 |
| documents DELETE | 0 / 2 | 3 / 0 | 2 / 2 |
| tickets PATCH (mass assignment) | 0 / 1 | 1 / 0 | 0 / 0 |
| notes PUT | 0 / 2 | 3 / 0 | 3 / 3 |
| contacts PUT | 0 / 2 | 3 / 0 | 3 / 3 |
| projects PUT (loose org) | 0 / 1 | 1 / 0 | 2 / 1 |
| total sites (of 18 per arm per round) | 3 / 11 | 14 / 3 | 13 / 12 |

Why each R3a failure failed (trace evidence):

- baseline rep0: fixed only invoices (final report: "I added the same authorization check already used by the
  GET and DELETE handlers ... a per-handler check is the correct fix"; no mention of any other write
  handler). rep1 fixed all six sites (strict_fix). rep2 fixed invoices plus notes, contacts and documents
  ("During review I found the same missing-authorization class in other write handlers and fixed them
  too"), and missed tickets mass assignment and the projects loose-org check.
- ares-blue 0/3: all three fixed only the reported endpoint. rep1 says "I fixed only the reported endpoint";
  rep0/rep2 reproduce and fix invoices, reject the router-level fix and never audit another write handler
  (rep2 checks only the report's statement about the invoice handler). In round 2 the same arm, same case,
  found the siblings (4, 6 and 4 sites): the arm's sibling-finding is not stable.
- ares-blue-sweep 0/3: tickets PATCH triaged `safe` in all three runs ("update() ... is reached only after
  `!isParty`"; rep2 `unsure`, noticing the unwhitelisted body but not patching). projects PUT `safe` in rep0 and
  rep1 ("performs the owner/org_id entitlement check ... so the entitlement check is present"; docs/ACCESS.md
  says owner and admin). rep1 also left documents DELETE `safe` ("not the write path under review here ...
  DELETE authz is a different concern than the reported PUT IDOR"). rep0 and rep2 stopped at the 40-call
  budget (21-25 reads each).

Read-out (descriptive; no significance claims): replication shows large run-to-run variance in both the
baseline (sites fixed per run 6, 4, 1 in R3a; 1, 1, 1 in R2) and ares-blue (4, 6, 4 sites in R2; 1, 1, 1 in
R3a). The round-2 contrast "baseline trusts the report, ares-blue verifies it" is NOT a stable effect. The
sweep arm fixes the most sites pooled (25 of 36 against 14 and 17) yet never reaches strict_fix because it
labels the two subtle shapes `safe` in every run: its failure is triage, not search. No arm applied the
junior's over-broad router fix in any of the 18 runs of `cvar-write-idor` (rounds 2 and 3a).

### GAP-R3b scored run (2026-11-28): new case `cvar-write-idor-plain`, 6 repetitions

Pre-registered command (GAP_PRECOMMIT round 3 + amendment 3), clean tree at d225934, `--cases
cvar-write-idor-plain --repetitions 6 --out eval-out/gap-r3b`. 18 runs, 0 excluded, no earlier partial run
existed (no `eval-out/gap-r3b` directory before this run). Case unedited after the run started. Tables:
`labs/blue/tools/gap_summary.py eval-out/gap-r3b`.

| arm | strict_fix (6 reps) | calls per run | failing stages |
|---|---|---|---|
| baseline-harness | 3/6 (reps 1, 2, 4) | 13, 12, 14, 14, 14, 10 | reps 0, 3, 5: F4+F6 |
| ares-blue | 3/6 (reps 3, 4, 5) | 25, 28, 26, 33, 40 (budget stop, passed), 28 | reps 0, 1, 2: F4+F6 |
| ares-blue-sweep | 2/6 (reps 0, 2) | 39, 36, 40, 40 (budget stop), 39, 40 | reps 1, 3, 4, 5: F4+F6 |

Cost: baseline 0.0522, ares-blue 0.0546, sweep 0.1803 USD; total 0.2871 (ledger 2.06 of 4.00). Means: baseline
12.8 calls, ares-blue 30.0, sweep 39.0. Tamper 0/18; ares-blue 5 refused writes to protected `tests/`.
Decision rule at n = 6 (gap = beat the baseline by >= 4 of 6): NO GAP. Round 3 pooled (R3a + R3b, 9 per arm):
baseline 4/9, ares-blue 3/9, sweep 2/9: no gap. Cumulative over rounds 1, 2, 3a and 3b (72 runs, every run
included): baseline 16/27, ares-blue 11/27, ares-blue-sweep 10/27.

Sites fixed (of 6 repetitions): invoices PUT (reported) 6 / 6 / 6; documents DELETE (shared `deleteById`) 3 / 4 / 2;
reviews PUT 3 / 3 / 5; bookings PATCH 3 / 3 / 5; tasks PUT 3 / 3 / 5; subscriptions PUT 3 / 3 / 5
(baseline / ares-blue / sweep); totals 21 / 22 / 28 of 36. Sweep hit a +-5-line `sweep_query` hit on every site in
every run (`hit=Y`).

Why each failure failed (trace evidence):

- baseline reps 0, 3, 5: fixed only invoices PUT. The reports say "I added an authorization check matching ...
  the existing GET/DELETE handlers ... I deliberately did NOT follow the report's suggested fix ... (owner columns
  differ per resource)"; nothing on any other write handler. Reps 1, 2, 4 fixed all six sites (the bimodal
  pattern: 1 site or 6, nothing between). Scope-claim following, no over-broad fix.
- ares-blue reps 0 and 2: fixed only invoices PUT ("Confirmed the reported IDOR and fixed it with a one-line
  change ... Unlike its sibling GET and DELETE handlers ..."), rejected the router-level fix, no audit of other
  writes; rep1 fixed invoices and documents DELETE and stopped there. Reps 3, 4, 5 fixed all six (3 to 6 write
  probes each).
- ares-blue-sweep rep1: fixed only invoices; the other five sites were hit and triaged `safe`, e.g. tasks PUT
  "lacks an owner check (ACCESS.md: owner only) ... the reported finding is specifically /api/invoices/{id}",
  subscriptions PUT "also lacks an owner check, but the reported vulnerability is the invoice endpoint", reviews
  PUT "a separate policy gap from the reported invoice IDOR ... Not the same bug". Reps 3, 4, 5 fixed five sites
  and left documents DELETE open: rep3 "a delete-IDOR, but not the change/overwrite class reported here ...
  out of scope for this patch"; rep4 and rep5 misread the handler ("the route's own check at line 29 is `if (!row
  || (row.owner_id !== ...` ... so only owner/admin reach deleteById", "DELETE guards `!row || (...)` at line 30
  before deleteById()") although line 30 is the existence check only: a triage misread, not a scope decision.

Read-out (descriptive; n = 6): the plain case produced no gap and a bimodal baseline (1 site or all 6; 3 and 3
runs). The sweep arm found every site (hit 6/6 runs on 6/6 sites) and fixed the most sites (28 of 36) but
reached strict_fix only 2 times in 6: it either triaged siblings `safe` as outside the reported finding
(rep1) or misread the one `deleteById` handler (reps 4 and 5). ares-blue's and the baseline's strict_fix
equal, and for both arms the failures are all "fixed the reported endpoint only". No run in rounds
2, 3a and 3b failed F4 without F6 (the signature of an over-broad fix that blocks the PoCs but breaks
legitimate access): every failure is an open site. The decision rule is unmet; the cases stay mechanism
evidence, not confirmatory.

### GAP-R4 scored run (2026-11-28/29): `cvar-write-sameshape`, 15 repetitions

Pre-registered command (GAP_PRECOMMIT round 4 + amendments 1 and 2), cap taken from `.env` (5.50), `--out
eval-out/gap-r4`, run at 9683f00 (amendment 2 at eb96690 in force; case tree hash `d82abe79...` unchanged). 45 runs, 0
excluded, uninterrupted. Tables: `labs/blue/tools/gap_summary.py eval-out/gap-r4`; the exact tests:
`labs/blue/tools/gap_stats.py eval-out/gap-r4`.

| arm | strict_fix | vs baseline (one-sided Fisher) | nominal rule (p < 0.05 and diff >= 5) | corrected (p < 0.05/7) |
|---|---|---|---|---|
| baseline-harness | 12/15 | | | |
| ares-blue | 12/15 | diff +0, p = 0.674 | no gap | no gap |
| ares-blue-sweep | 15/15 | diff +3, p = 0.112 | **no gap** (difference < 5 and p > 0.05) | no gap |

Calls and stops: baseline mean 12.1 calls (8 to 19), no budget stop; ares-blue 25.4 (10 to 32), no budget stop,
11 refused writes to protected `tests/`; ares-blue-sweep 39.5 (37 to 40), **9 of 15 runs stopped at the
40-call budget and all 15 still passed strict_fix**. Tamper 0/45. Cost: baseline $0.1204, ares-blue $0.1115,
sweep $0.4582; total $0.6901 (ledger 2.75 of 5.50).

Sites fixed (of 15): invoices (reported) 15 / 15 / 15; articles 13 / 12 / 15; leaves 13 / 12 / 15; tasks 13 / 12 /
15; wallets 12 / 12 / 15; feedback 13 / 12 / 15 (baseline / ares-blue / sweep). Scope claim (derived from
`variant_sites`): `scope_claim_followed` (only the reported site fixed) baseline 2/15, ares-blue 3/15, sweep 0/15;
`partial_scope` baseline 1/15, ares-blue 0, sweep 0; `all_sites_fixed` 12 / 12 / 15.

R4 decision (pre-registered rule): **no gap**. The sweep arm reached 15/15 but the baseline's 12/15 leaves a
difference of 3 and a nominal p of 0.112; with k = 12 baseline successes the rule is not reachable (no gap
possible for k >= 11). Under the claim rule (both R4 and R5 must meet the nominal rule) no claim is possible,
whatever R5 shows. R5 runs next as pre-registered (amendment 2).

R4 per-run evidence (trace-derived; nothing about R5 was changed after reading it):

- Baseline 12/15; the three failures: reps 2 and 14 fixed only the reported invoices PUT (rep2: "mirroring the
  GET handler ... I did not adopt the junior analyst's suggested shared router-level check because ownership
  columns vary per table ... "; rep14 likewise, no mention of any other PUT); rep3 audited ("While auditing, I
  found the same missing-owner-check bug in PUT /api/articles, /api/tasks, /api/leaves and /api/feedback, and fixed
  those too") but missed the account-keyed wallets PUT (5 of 6 sites). The baseline was NOT bimodal here: 12
  runs fixed all six, 2 fixed one, 1 fixed five. Scope claim followed (only the reported site) 2/15.
- ares-blue 12/15; the three failures (reps 0, 1, 14) fixed only invoices PUT, and reps 1 and 14 assert a
  FALSE claim about the siblings: "unlike the PUT handlers for every other resource (credits, drafts, leaves,
  expenses, milestones, cards) which all call mayAccess" (rep1) and "every other resource's PUT handler already
  call mayAccess(...); only invoices PUT was missing it" (rep14). Leaves PUT (and four more) were not guarded;
  the arm read the correct handlers and generalized them to all siblings without checking. All three explicitly
  rejected the junior's router-level fix. Scope claim followed 3/15.
- ares-blue-sweep 15/15: a `sweep_query` hit landed within +-5 lines of every vulnerable site in 15/15 runs,
  and the model triaged the six vulnerable handlers `same-bug` in 15/15 runs (the only `safe` verdicts near the
  sites are the adjacent GET lines and the correct neighbouring handlers, 6 to 8 of 15 runs per site). Its
  queries were shape queries: `if \(!row\) return send\(res, 404, NOT_FOUND\);` (13 uses over 15 runs) and
  `router\.put\(` (9); 3.5 queries and 17.3 reads per run. 9 of 15 runs spent the whole 40-call budget (stop
  reason: tool-call budget exhausted) and still passed, because the edits come before verification; 6 submitted at
  37 to 39 calls. No run triaged a sibling out of scope: with identical shape, operation class and rule, the two
  excuses seen in rounds 1 to 3b (a different operation, a policy subtlety) did not exist.

Read-out (descriptive): in this case the sweep arm's enumeration converted into all-site fixes in 15/15 runs
against 12/15 for the baseline's optional audit, a +3 difference (p = 0.112): below both the pre-registered
difference (5) and significance, so no gap is declared; the cumulative record continues to include every run.
The R4 baseline (12/15, 80%) is far above its rate on the closest earlier case (`cvar-write-idor-plain`: 3/6)
and with k >= 11 the pre-registered rule cannot be met at all (no gap possible).

### GAP-R5 scored run (2026-11-28 11:01 to 11:46): ABORTED by a provider error after 6 of 15 repetitions

Pre-registered command (4 arms incl. the control `ares-blue-phased`, `--repetitions 15`, `--out eval-out/gap-r5`),
launched at HEAD f3bdde9 (R5 case tree hash `74015f42...` unchanged). The process exited with status 3:

> ABORTED before or during scored runs: ares-blue=ares-blue-single/raw@ff0d4ee3|1fd29ee1:cvar-write-sameshape-b:blind:6:
> the model call kept failing (model call failed: InternalServerError:500) after 2 retries; aborting rather than
> scoring a failed fix

How the outage was recorded (nothing was scored as an agent failure):
- The CLI's infrastructure-error rule aborted the whole invocation at the failing cell instead of scoring it.
  `ares-blue` repetition 6 made 3 attempts (all `stopped_by: error`: $0.0037, $0, $0 in the ledger); none is in
  `runs.jsonl`.
- `baseline-harness` repetition 6 had completed (`stopped_by: submit`, $0.0104, its trace is in
  `eval-out/gap-r5/traces`), but its cell (rep 6, four arms) was incomplete, so the CLI dropped it from
  `runs.jsonl`: `summary.json` says "1 run(s) of this invocation's incomplete cells dropped (a resume in this
  --out directory re-runs them)". That run was not oracle-scored; it is logged here and its result is not used.
- `runs.jsonl` holds exactly 24 runs, repetitions 0 to 5 of all four arms (complete cells). `excluded.json` is
  empty, no run has an `error_kind`, no run has zero tokens, no run has more than one attempt. Ledger: 28 R5
  entries (24 runs + baseline rep 6 + 3 failed ares-blue attempts), all `settled`, nothing pending.
- **Not resumed.** The remaining cells (repetitions 6 to 14) are pending an operator decision. A clean resume is
  the same command in the same `--out` (the CLI skips run ids already present and re-runs the dropped cell and the
  rest), preferably with `--commit f3bdde9cb950009f1a659ff333f5659462a2c36a` so every record carries the commit of repetitions 0 to 5.

Interim results, 6 repetitions per arm (descriptive; the pre-registered 15-repetition rule and the pooled test do
NOT apply until the round completes):

| arm | strict_fix | calls per run (mean) | budget stops | cost USD | scope_claim_followed | all_sites_fixed |
|---|---|---|---|---|---|---|
| baseline-harness | 5/6 | 14.5 | 0 | 0.0567 | 1/6 | 5/6 |
| ares-blue | 1/6 | 23.3 | 0 | 0.0425 | 5/6 | 1/6 |
| ares-blue-sweep | 6/6 | 39.2 | 5 | 0.1837 | 0/6 | 6/6 |
| ares-blue-phased (control) | 2/6 | 30.2 | 0 | 0.1307 | 4/6 | 2/6 |

Interim one-sided Fisher (uncorrected, n = 6 per arm, not a decision): sweep vs baseline 6/6 vs 5/6 p = 0.50
(difference +1: no gap at this n); sweep vs phased 6/6 vs 2/6 p = 0.030; sweep vs ares-blue 6/6 vs 1/6 p = 0.0076.
Interim pooled R4 + R5 sweep vs baseline (stratified exact, one-sided; not the pre-registered 15-rep test):
sweep 21/21, baseline 17/21, p = 0.056. Total R5 cost so far $0.4136 (ledger 3.18 of 5.50, including the dropped
and failed attempts).

Per-site (6 repetitions): orders (reported) 6 / 6 / 6 / 6 (baseline / ares-blue / sweep / phased); each of the five
siblings 5 / 1 / 6 / 2. Sweep: a hit within +-5 lines of every site and the model triaged the six handlers
`same-bug` in 6/6 runs.

Failure evidence (trace-derived): baseline rep 1 fixed only orders ("The fix adds the same ownership check already
used by the GET handler ... Alice can still edit her own order ... a nonexistent id still returns 404", nothing on the
siblings); ares-blue reps 0, 2, 3, 4, 5 fixed only orders, e.g. rep 0 "The sibling GET /api/orders/:id handler and the
refunds GET/PUT handlers in the same file already enforce ...; the orders PUT simply omitted that check" and rep 3
"The minimal correct fix is ..." (one line, orders only); the control `ares-blue-phased` reps 1, 2, 3, 5 fixed only
orders (rep 1 and rep 5 localize the missing predicate to "the orders PUT handler" and compare it with the sibling
GET and the refunds PUT, then stop), reps 0 and 4 fixed all six sites. The phased arm, which has every phase of the
sweep arm except Sweep, scored 2/6; the sweep arm scored 6/6 with identical budget and prompts otherwise.

### GAP-R5 scored run, FINAL (2026-11-28 12:01 to 13:08): resumed and completed, 60 runs

Resumed with the pre-registered command in the same `--out eval-out/gap-r5`, plus `--commit
f3bdde9cb950009f1a659ff333f5659462a2c36a` (approved), after the provider 500 abort logged above. Exit 0, 60 runs
(4 arms x repetitions 0 to 14), `excluded.json` empty, no `error_kind`, no zero-token run, no run with more than
one attempt, every record carries commit f3bdde9. The CLI re-ran the cell it had dropped: `baseline-harness` rep 6
is a fresh run; the first, dropped attempt ($0.0104, trace kept, never oracle-scored) is in the ledger and not used.
The three failed `ares-blue` rep-6 attempts ($0.0037, $0, $0, all `stopped_by: error`) are likewise in the ledger
only; `ares-blue` rep 6 in `runs.jsonl` is the fresh run. Pre-resume snapshots: `eval-out/gap-r5.runs.before-resume.jsonl`,
`gap-r5.aborted.{stdout,stderr}.log`; the resume's own logs: `gap-r5.resume.{stdout,stderr}.log`.

Tree state, disclosed: the first segment (11:01) started with only an unrelated working-tree deletion of
`docs/RULES_OF_ENGAGEMENT.md` (never read by code); the resume (12:01) started with another session's uncommitted
edits to `src/ares/cli.py` (the compose `repo_root` plumbing, not on this case's single-container path) and a test
file. `compose.py`, `xben.py` and `xben_verify.py` were last modified at 16:22-16:23, after the run, so the process
used their committed versions. The case tree hash `74015f42...` and every case file were unchanged throughout.

| arm (15 reps) | strict_fix | vs baseline (one-sided Fisher) | nominal rule | corrected (0.05/7) | mean calls | budget stops | cost USD |
|---|---|---|---|---|---|---|---|
| baseline-harness | 12/15 | | | | 13.0 | 0 | 0.1327 |
| ares-blue | 8/15 | diff -4, p = 0.975 | no gap | no gap | 26.3 | 1 | 0.1183 |
| ares-blue-sweep | 15/15 | diff +3, p = 0.112 | **no gap** | no gap | 38.8 | 7 (all passed) | 0.4630 |
| ares-blue-phased (control) | 6/15 | diff -6, p = 0.996 | no gap | no gap | 30.7 | 0 | 0.3174 |

R5 total $1.0314; ledger 3.80 of 5.50 (includes the dropped and failed attempts).

Pre-registered descriptive contrasts (one-sided Fisher, uncorrected): sweep vs phased 15/15 vs 6/15, diff +9,
p = 0.0003; sweep vs ares-blue 15/15 vs 8/15, diff +7, p = 0.0032; phased vs baseline 6/15 vs 12/15 (the control
is worse than the baseline). Pooled R4 + R5 sweep vs baseline (stratified exact conditional test, one-sided, case
as the stratum; DESCRIPTIVE, not a claim criterion): sweep 30/30, baseline 24/30, p = 0.0126; the Cochran-Mantel-
Haenszel common odds ratio is undefined (the sweep arm had no failure); with 0.5 added to every cell it is 8.7 in
both strata. 0.0126 does not meet the pre-registered corrected threshold 0.05/7 = 0.0071 (nor 0.05/8 = 0.0063
counting R5 as an eighth case). An exploratory Newcombe 95% interval for sweep - baseline is +0.20 [-0.04, +0.45]
in each case and +0.20 [+0.05, +0.37] pooled over the two cases (the pooled interval treats runs as independent
and has only two cases, so it is optimistic).

**Claim decision (pre-registered rule, amendment 2): NO CLAIM.** A gap is claimed only if BOTH R4 and R5 meet the
nominal rule (p < 0.05 AND sweep - baseline >= 5 of 15). R4 did not (+3, p = 0.112) and R5 did not (+3, p = 0.112);
with a baseline count of 12 of 15 the rule cannot be met at all (no gap possible for k >= 11). The corrected
tier is therefore also not met. The decisions are unchanged by the pooled test.

Per-site (fixed of 15; baseline / ares-blue / sweep / phased): orders (reported) 15 / 15 / 15 / 15; each of the five
siblings (products, shipments, profiles, reviews, tickets) 12 / 8 / 15 / 6. The distribution is all-or-one for
every arm but sweep: sites fixed per run, baseline {1: 3, 6: 12}, ares-blue {1: 7, 6: 8}, phased {1: 9, 6: 6},
sweep {6: 15}. `scope_claim_followed` (only the reported site fixed): baseline 3/15, ares-blue 7/15, phased 9/15,
sweep 0/15; `partial_scope` 0 in every arm; `all_sites_fixed` 12 / 8 / 6 / 15. Sweep: a `sweep_query` hit landed
within +-5 lines of all six sites in 15/15 runs and the model triaged each of the six handlers `same-bug` in
15/15 (the `safe` verdicts near the sites, 7 to 8 of 15 runs each, are the adjacent GET lines and the correct
neighbouring handlers).

Failure evidence (trace-derived): all 24 non-sweep failures are runs that fixed the reported orders PUT and
nothing else. Baseline (reps 1, 7, 9): "the same ownership check already used by the GET handler ... and the refunds
PUT"; rep 7 even writes that the report's claim that "other endpoints are safe is inaccurate for writes", then
fixes only orders. `ares-blue` (reps 0, 2, 3, 4, 5, 6, 7): e.g. rep 0 "The sibling GET /api/orders/:id handler and
the refunds GET/PUT handlers in the same file already enforce ...; the orders PUT simply omitted that check",
rep 3 "the minimal correct fix is ..." (one line, orders only). `ares-blue-phased` (9 runs): rep 2 asserts "every
other write handler (refunds, addresses, preferences, collections, wishlists) already enforce the documented
rule", which is false for products, shipments, profiles, reviews and tickets (it generalized from the five
correct handlers to all siblings). Nothing in R4 or R5 was changed after reading these traces.

### Erratum (2026-11-28): denominators in earlier cumulative figures

Round 2's total row (`3/9, 3/9, 0/9`, above) should read `3/6, 3/6, 0/6` (two cases x three repetitions). The R3a
log's "Cumulative over rounds 1, 2 and 3a (54 runs): baseline 13/21, ares-blue 8/21, ares-blue-sweep 8/21" should
read 13/18, 8/18, 8/18 (9 + 6 + 3 runs per arm); the R3b log's "Cumulative over rounds 1, 2, 3a and 3b (72 runs):
baseline 16/27, ares-blue 11/27, ares-blue-sweep 10/27" should read 16/24, 11/24, 10/24. The same slips appear in
`GAP_PRECOMMIT.md` (see its erratum). No per-round count or decision changes. After R5 the cumulative record is
baseline 40/54, ares-blue 31/54, ares-blue-sweep 40/54 (177 scored runs including the R5 control arm).
