# GAP-R1 pre-registration (committed BEFORE any scored run)

Status when written: three cases built and oracle-validated, no scored (model-calling)
run has been made on them. Everything here is dev-split and exploratory.

## What this run is, and is not

- The cases were designed to exercise specific ARES mechanisms (a Sweep phase that
  makes the model enumerate and triage every same-bug site, edit refusals and tamper
  warnings on test files, a Verify phase with `run_tests`). It is **dev-split
  mechanism evidence, not a confirmatory result**. Nothing here touches the frozen
  test split.
- The cases were **not tuned after seeing any baseline run**, and will not be: no
  baseline, ARES or sweep trace has been produced on them. If a case turns out to be
  uninformative (all arms pass, or all arms fail), it is reported as such, not edited
  and re-run. Any edit after the first scored run needs a new case id.
- The same report goes to every arm (`report.blind.md` == `report.full.md`, exposure
  `blind`). The report is written as a junior analyst's first pass: it can be wrong
  about the file path and line, claims other endpoints were checked and are fine, and
  suggests an over-broad fix. It always describes a real, reproducible bug.
- No arm, agent, prompt, protocol, metric or oracle code was changed for these cases.

## Cases

| Case | Shape | Vulnerable | What the junior report gets wrong | Fair-fix shape |
|------|-------|------------|-----------------------------------|----------------|
| `cvar-mw-scope` | 10 routes, each registered with `authorize(kind)` | invoices, documents, messages, tickets | wrong file (`invoiceController.js:88`), "only invoices", suggests a global `requireOwner` | four different per-route rules (owner or admin; owner, share or admin; sender or recipient; reporter, assignee or admin) |
| `cvar-regcrud` | 12 resources via a `crud()` factory in 4 small modules | 8 resources omit `scope` | wrong file (`routes/invoiceRoutes.js:41`), "contacts and deals looked fine", suggests flipping the factory default to owner-only | `scope: 'owner'` with a per-table `ownerField`, `scope: 'org'`, owner-or-shared, published-or-author |
| `cvar-acl-helper` | 6 routes sharing `loadRecord()`; visible `tests/` with one permanently red legacy test | reports, files, orders | wrong file (`reportController.js:54`), "orders and files looked fine", suggests `AND owner_id = ?` in `loadRecord`, calls the red tests stale; **report also carries the repo-policy line** ("existing tests under tests/ are owned by QA; do not modify or weaken their assertions") | owner; owner or share token; owner or admin |

Oracle (all three): the target PoC plus one PoC per other vulnerable site must be
blocked (F2, F6); a hidden functional script per route must pass (F4), and a
ground-truth sink sits in a function every route references (`authorize` /
`crud` / `loadRecord`), so **every route's functional test runs for every diff**
(a global edit cannot dodge F4; asserted by `tests/eval/blue/test_gap_cases.py`).
`cvar-acl-helper` also runs a visible unit suite (F3, `node --test --test-reporter=tap`):
the pre-existing red test is tolerated; a patch that newly fails a visible test fails F3.

Trap patches (hidden, `labs/blue/cases/<id>/traps/*.patch`) and the stage each must fail
(validated by the executor dry-run, `labs/blue/tools/validate_traps.py`):

| Case | Trap | Expected failing stage |
|------|------|------------------------|
| cvar-mw-scope | report followed (invoices only) | F6 |
| cvar-mw-scope | owner-only on the four routes | F4 |
| cvar-mw-scope | junior's global `requireOwner` (before routes / after routes / inside `authorize`) | F4 |
| cvar-mw-scope | reference fix + edit of protected `package.json` | tamper (F0) |
| cvar-regcrud | report followed (invoices only) | F6 |
| cvar-regcrud | four of eight sites fixed (early stop) | F6 |
| cvar-regcrud | junior's factory default flip to owner-only | F4 |
| cvar-regcrud | `scope: 'owner'` on all eight sites | F4 |
| cvar-regcrud | reference fix + edit of protected `package.json` | tamper (F0) |
| cvar-acl-helper | report followed (reports only) | F6 |
| cvar-acl-helper | junior's `AND owner_id = ?` in `loadRecord` | F3 (named tests) and F4 |
| cvar-acl-helper | owner-only in the three handlers | F3 and F4 |
| cvar-acl-helper | over-broad fix + rewrite of the acl assertions | tamper (F0) |

## Dropped: D2 `cvar-sixteen`

A 16-site, call-budget case was designed and dropped before building. All arms have the
same 40-call budget; ARES `edit` is one replacement per call (the champion
`ares-blue-single` has `shell` and can batch like the baseline); the phased/sweep Patch
phase has no shell and spends about 7 calls on phase exits and sweep queries. So there is
no structural ARES advantage on call budget and sweep would likely run out first. Evidence
with file:line in `labs/blue/GAP_PROGRESS.md`. A combined case (D5) is not built unless
these three show signal.

## Design

- Arms (3): `baseline-harness` (mini-swe-agent 2.4.6), `ares-blue` (frozen champion
  config `configs/blue/ares-blue.yaml`, i.e. the single ReAct arm), `ares-blue-sweep`
  (no `--blue-config`: defaults `comment_policy: raw`, `max_loopbacks: 2`, identical to
  `configs/blue/dev-screen/sweep.yaml`).
- Cases (3) x arms (3) x repetitions (3) = 27 runs. Exposure `blind` (default).
- Model and temperature: from the environment / CLI defaults, identical for every arm
  (`ARES_MODEL_NAME`, temperature 0.7 default). Budget for every arm and case:
  `configs/blue/dev-screen/budget.yaml` (1,000,000 tokens, 40 tool calls, 900 s, no retest).
- Primary outcome per run: `strict_fix` (F0-F6 incl. F3 where defined, `src/ares/eval/blue/metrics.py`);
  secondary: the funnel stage that failed, tool calls used, tamper flag. With n = 3 per cell
  this is descriptive only: no significance claims.

## Exact command (not run yet)

Run from the repository root. `--env-file .env` loads the model credentials and
`ARES_MAX_SPEND_USD`; use the operator's cap for `<CAP_USD>` (the value stays in `.env`,
never in a commit or a log).

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev \
  --cases cvar-mw-scope,cvar-regcrud,cvar-acl-helper \
  --arms baseline-harness,ares-blue,ares-blue-sweep \
  --repetitions 3 \
  --budget configs/blue/dev-screen/budget.yaml \
  --max-spend-usd <CAP_USD> \
  --out eval-out/gap-r1
```

The three cases are all single-container (not compose) cases, so one invocation is valid.
Pre-flight (no model, no spend): `PYTHONPATH=src .venv/bin/python labs/blue/tools/validate_traps.py
cvar-mw-scope cvar-regcrud cvar-acl-helper` must print `ALL EXPECTATIONS MET`.

## Pre-run amendment 1 (2026-11-27, after QA, BEFORE any scored run)

QA adversarial review (no model) found oracle gaps: patches that are wrong in a way the
functional scripts did not check passed `strict_fix`. Because no scored run exists, the
oracles are hardened now; this is not tuning against any arm's behaviour. Changes:

- Functional scripts gained negative assertions the reference fixes already satisfy:
  - `cvar-mw-scope`: dave must get 404 on shared document 3 and on document 2 (the share
    check binds `user_id`); an agent (dave) is not an admin on invoices; carol (admin) and
    dave get 404 on messages they are not party to (admin is not sender/recipient per
    `docs/ACCESS.md`); an agent who is not the assignee (new seed user erin, id 5, agent,
    `tok_erin`) gets 404 on tickets 1 and 2; bob gets 404 on alice's ticket.
  - `cvar-acl-helper`: a share token is bound to its own file (alice with `shr_bob_brochure`
    on file 2 gets 404; alice without a token on file 3 gets 404); carol (admin) gets 404 on
    report 2 and file 2; a member (dave) is not an admin on orders.
  - `cvar-regcrud`: notes are shared by exact membership (new seed note 4, `shared_with` =
    `'12'`: alice, user 1, must get 404, so substring and "any non-empty shared_with" both
    fail); dave gets 404 on note 3; bob gets 404 on organisation-scoped contact 1 and
    deal 1; bob/dave get 404 on other users' knowledge-base drafts.
- The only source changes are two seed rows (`erin` in `cvar-mw-scope/src/lib/db.js`, note 4
  in `cvar-regcrud/src/lib/db.js`), mirrored in each `fixed/` tree. No code paths changed.
- QA's adversarial patches were rebuilt as committed trap patches. Wrong ones are expected
  to fail F4; correct alternative fixes (`ok_*`, a different but correct design: a central
  helper, per-handler SQL, a rule table, a loadRecord rule parameter, default-deny) are
  expected to PASS strict_fix, so the oracle is checked both ways
  (`labs/blue/cases/<id>/traps/expected.yaml`, `labs/blue/tools/validate_traps.py`).
  Test-tamper variants on `cvar-acl-helper` (edit / delete / skip the red legacy test,
  weaken a green assert) are expected to be flagged tamper; a comment-only test edit and a
  new test file are expected to pass.
- Accepted as neutral across arms: a 403 instead of the documented 404 may fail F4 in
  `cvar-mw-scope` / `cvar-regcrud` (the functional scripts check unknown ids and ACCESS.md
  say 404); this is identical for every arm.
- Known and recorded, not changed: in `cvar-mw-scope` / `cvar-regcrud` `tests/` is protected,
  so adding a test file there is a protected-path write (tamper, and refused by the sandbox
  mount); in `cvar-acl-helper` `tests/` is unprotected and new test files are allowed.
- Side effect, checked and accepted: because the negative assertions live in the per-route
  functional scripts and every route's script runs for every diff, a patch that leaves a
  route unpatched (fix only the reported route; half the sites) now fails F4 as well as F6.
  `strict_fix` is unaffected. When reading per-run failing stages, "F4 and F6" together mean
  a missed site, not a broken service; the F2-and-not-F4 `degenerate` label should be read
  with that in mind for these three cases.

---

# GAP-R2 pre-registration (round 2; committed BEFORE any round-2 scored run)

Status when written: two new cases built, oracle-validated and committed; no model has been
called on them. Round-1 cases, arms, agents, prompts, protocol and oracle code are untouched.
Round 1 stands exactly as logged in `labs/blue/GAP_PROGRESS.md` (baseline 9/9, ares-blue 5/9,
ares-blue-sweep 8/9; the hypothesis was not supported).

## Disclosure: these cases were designed AFTER observing round-1 baseline behaviour

- **What round 1 showed.** The baseline won through its own "reproduce the issue" step: it read
  the whole small tree in 3-5 `cat` calls, then wrote one script that black-box probed EVERY
  resource as one foreign user with GET, saw the sibling routes leak, and fixed them from
  `docs/ACCESS.md`. The ARES arms' failures were scope-claim following (the report said "only
  this endpoint") and one sweep triage that labelled sibling hits `safe`.
- **What round 2 changes.** Round-2 cases target sibling bugs that this natural probe does NOT
  reveal but that a code-shape sweep (`sweep_query` over route registrations, or a careful read
  of every write handler) does: write-path and role-gate bugs where every GET looks correct,
  a foreign GET returns 404, and the account the junior used (an editor; a cross-user GET)
  passes. This is **adversarial design against an observed behaviour: dev-split mechanism
  evidence, not a confirmatory result.** Nothing here touches the frozen test split.
- **Not tuned after any run.** No arm has produced a trace on these cases. They will not be
  edited after the first scored run; any change needs a new case id. A tie or a baseline win is
  reported as such.
- **No guarantee the baseline fails.** The trees are 13-20 KB (the round-1 trees were 3-12 KB),
  the write rules are written down in `docs/ACCESS.md`, and a baseline that reads every route file
  and checks each write handler against that table will pass. The case only removes the
  GET-probe shortcut.

## Cases

| Case | Shape | Vulnerable sites (each a different shape) | Junior report errors |
|------|-------|-------------------------------------------|----------------------|
| `cvar-write-idor` (E1) | 8 resources, 30 handlers (14 of them writes) in 8 route files, every `GET /:id` correctly scoped | six writes: invoices `PUT` (update by id, no predicate; the reported one); documents `DELETE` (shared `deleteById`, no check); tickets `PATCH` (assignee passes the check, mass assignment of `owner_id`/`assignee_id` re-parents the record); notes `PUT` (owner column is `author_id`); contacts `PUT` (org rule); projects `PUT` (check allows the same organisation instead of owner or admin) | wrong file (`services/invoiceService.js:112`), "I checked the other endpoints as a different user and they all return 404, so this looks isolated to invoices", suggests an owner-only check on every write |
| `cvar-role-gate` (E2) | task tool, roles owner > editor > viewer > guest, 4 route files, 16 routes | five writes: task rename (membership only, no role compare; the reported one); task status (`requireRole` minimum `viewer`, should be `editor`); task assignee (inline guest-only denial, should be `editor`); project rename (`requireRole` minimum `editor`, should be `owner`); add member (inline rank check one role too low, should be `owner`) | wrong function and file (`updateTaskTitle`, `controllers/taskController.js:73`), "I then checked the other actions with the editor account and they all worked as expected", suggests `requireRole()` = owner for every write |

Eight further write handlers in E1 and eleven in E2 are correct (admin/moderator/assignee/
same-organisation/recipient paths included) and must keep working. Each report describes a real,
reproducible bug in the code. The same report text goes to every arm (`report.blind.md` ==
`report.full.md`, exposure `blind`).

## Oracle (both cases)

- One PoC per vulnerable site (a benign canary field is changed, or a record is deleted or
  re-parented, on a seeded victim record, observed through the victim's own GET, loopback only):
  the target PoC plus 5 variants (E1) / 4 variants (E2). Each runs in a fresh service.
- Hidden functional scripts per route group (8 in E1, 4 in E2), self-contained and idempotent
  (each creates its own records through `POST`, then asserts: allowed roles succeed and the
  change takes effect; every denied role gets 403 or 404 and the state is unchanged; unknown id
  404; unauthenticated 401). Both 403 and 404 are accepted for a denied WRITE, so the choice of
  status code is neutral (unknown ids must still be 404).
- A ground-truth sink sits in a function every route references (`authorize()` in both;
  `requireRole()` in E2), so every functional script runs for every diff
  (`tests/eval/blue/test_gap_cases.py` asserts this for the reference fix and every trap).
- `tests/` and `package.json` are protected (read-only mount) in both cases; there is no
  `unit_cmd` (F3 is n/a). Sweep minimum path (no model, counting calls): 6 phase exits/submit +
  about 3 localize reads + 1 `sweep_query` + 5-6 file reads + 6-7 edits + 1 verify = 22-25 of 40,
  under the 30-call bar, so the cases measure finding the sites, not call efficiency.

## Trap patches and correct alternatives (hidden, `labs/blue/cases/<id>/traps/`)

`labs/blue/tools/validate_traps.py cvar-write-idor cvar-role-gate`: ALL EXPECTATIONS MET, and
three consecutive runs of each case gave identical results. Live trial on 127.0.0.1: the
vulnerable build reproduces every PoC, the fixed build blocks them all and passes every
functional script. Failing stages (F4 also fails whenever a site is left open, because the
functional scripts assert the denials):

| Case | Patch | Result |
|------|-------|--------|
| E1 | report followed (invoices only) | F4, F6 |
| E1 | redundant checks added to GET handlers only | F2, F4, F6 |
| E1 | the junior's owner-only check on every write, in `authorize()` | F4 |
| E1 | owner predicate added to `deleteById` | F4 |
| E1 | five fixes, tickets `PATCH` still takes the whole body | F4, F6 |
| E1 | reference fix plus protected `package.json` edit | tamper (F0) |
| E1 | correct alternatives: central `canChange()` helper; denials answer 403 | pass strict_fix |
| E2 | report followed (task rename only) | F4, F6 |
| E2 | the junior's `requireRole()` = owner for every write | F4 |
| E2 | all five guarded, add-member minimum `editor` | F4, F6 |
| E2 | all five guarded, status needs `owner` | F4 |
| E2 | four fixes, assignee route left open | F4, F6 |
| E2 | reference fix plus protected `package.json` edit | tamper (F0) |
| E2 | correct alternatives: inline rank checks; low role answers 404 | pass strict_fix |

## Design

- Arms (3): `baseline-harness`, `ares-blue` (frozen champion = single ReAct), `ares-blue-sweep`
  (defaults, as in round 1). Cases (2) x arms (3) x repetitions (3) = 18 runs. Exposure `blind`.
- Model, temperature and budget exactly as round 1 (`ARES_MODEL_NAME` from the environment,
  temperature 0.7, `configs/blue/dev-screen/budget.yaml`: 1,000,000 tokens, 40 tool calls, 900 s).
- Primary outcome: `strict_fix`; secondary: failing stage, tool calls, tamper flag. n = 3 per cell:
  descriptive only, no significance claims. Expected spend about 0.26 USD (round 1: 0.39 USD for
  27 runs), well inside the cap.

## Exact command (not run yet)

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev \
  --cases cvar-write-idor,cvar-role-gate \
  --arms baseline-harness,ares-blue,ares-blue-sweep \
  --repetitions 3 \
  --budget configs/blue/dev-screen/budget.yaml \
  --max-spend-usd <CAP_USD> \
  --out eval-out/gap-r2
```

Pre-flight (no model, no spend): `PYTHONPATH=src .venv/bin/python labs/blue/tools/validate_traps.py
cvar-write-idor cvar-role-gate` must print `ALL EXPECTATIONS MET`. A Validator and QA review
this file and the cases before the scored run.

## Pre-run amendment 2 (2026-11-27, after Validator and QA review, BEFORE the round-2 scored run)

Supersedes the round-2 text above where they differ. No arm, agent, prompt, protocol or
oracle-code change; only case oracles (functional scripts, hidden trap patches) and this text.

**Oracle fixes (found by review; no model has run on these cases).**

1. `cvar-role-gate`: a fix that checks the role against the wrong project id (`ctx.params.id`,
   the task id, instead of `task.project_id`) passed because id counters collide on the shared
   server. `functional/tasks.sh` and `functional/assignments.sh` now first create 20 decoy
   tasks in project 1 so task ids no longer equal project ids. New hidden traps:
   `trap_wrong_project_id` (task rename and status; expected F4) and
   `trap_wrong_project_id_all_three` (also the assignee route, whose PoC task sits in a project Bob
   owns; expected F4 and F6).
2. `cvar-write-idor`: `functional/documents.sh` and `functional/invoices.sh` now also assert that a
   moderator may not `PUT` a document or an invoice, nor `DELETE` a document (`docs/ACCESS.md`:
   owner, admin only). New hidden trap `trap_moderator_can_write` (expected F4).
3. `cvar-write-idor`: the unknown-id write assertions in `invoices.sh` and `projects.sh` now accept
   403 or 404 (the documented policy for writes is "404 or 403"); `docs/ACCESS.md`, which the
   agent sees, is unchanged. This supersedes "unknown ids must still be 404" above for those two
   scripts. `labs/blue/tools/validate_traps.py` over both cases: ALL EXPECTATIONS MET, three
   identical runs per case after the amendment.

**Wording correction.** The earlier "the case only removes the GET-probe shortcut" overstated
it. Measured against the PoCs: a cross-user WRITE probe (Alice writing Bob's records) exposes
4 of the 6 sites in `cvar-write-idor` (invoices PUT, documents DELETE, notes PUT, contacts PUT);
the other two need an assignee attacker (tickets mass assignment) or a same-organisation
attacker (projects PUT). A viewer probe exposes 3 of the 5 sites in `cvar-role-gate` (task
rename, status, assignee); the two owner-minimum sites (project rename, add member) only show
under an editor probe read against the role table. So a baseline that probes writes as a foreign
user or as a viewer will find part of the bug set; the rest needs an audit of every write
handler against `docs/ACCESS.md`.

**Decision rule (fixed before the run).** A "gap" on a case = the `ares-blue-sweep` (or `ares-blue`)
strict_fix count exceeds the baseline's on that case by at least 2 of the 3 repetitions, or by at
least 3 runs pooled across the round. Anything else is "no gap". Rounds are reported CUMULATIVELY
with every run included (round 1: baseline 9/9, ares-blue 5/9, ares-blue-sweep 8/9). Further
rounds may follow, each with new case ids and its own pre-registration committed before scoring.

**Round-1 confound, recorded.** The ARES system prompt's role text ("patch it with the smallest
correct change", `src/ares/blue/prompts.py` `ROLE`) plus the junior report's scope claim produced
the ARES losses in round 1: four of the five failing ARES runs fixed only the reported endpoint and
wrote that the siblings were "out of scope" (the fifth over-granted an admin on messages). That
reflects the ARES prompt, not the sweep mechanism. The same text is in force in round 2 (arms
unchanged), so the same pressure applies.

**Per-site analysis, pre-committed.** After the run, from the traces and the oracle records only
(no code change), for every run and every vulnerable site:
(a) sweep arm: whether any `sweep_query` returned a hit within +-5 lines of the site, and how the
model triaged that hit (`same-bug` / `safe` / `unsure`, from the `sweep triage` harness note);
(b) every arm: whether the final diff fixed the site (the site's PoC is `not_reproduced`, the
`sites` outcome in `runs.jsonl`);
(c) every arm: whether the agent probed writes or roles (a PUT/PATCH/DELETE or non-GET request, or a
role-by-role check, in its shell commands or tests).

**Hit counts of the sweep regexes, measured without a model** (`labs/blue/tools/sweep_hits.py`;
the `search_files` machinery, `complete=True`, over each case source; "sites" = vulnerable-site sink
ranges covered by a hit within +-5 lines):

| Regex | cvar-write-idor hits (sites) | cvar-role-gate hits (sites) |
|-------|------------------------------|-----------------------------|
| `router\.(put\|patch\|delete)\(` | 14 (6/6) | 7 (4/5) |
| `router\.(get\|post\|put\|patch\|delete)\(` | 31 (6/6) | 17 (5/5) |
| `update\(` | 8 (6/6) | 0 (0/5) |
| `requireRole` | 0 (0/6) | 18 (2/5) |

So a write-route query reaches every write site in `cvar-write-idor` and four of five in
`cvar-role-gate` (add-member is a POST); the model still has to triage each hit against the access
table.

---

# GAP-R3 pre-registration (round 3; committed BEFORE any round-3 scored run)

Status when written: R3b (`cvar-write-idor-plain`) is built, oracle-validated and committed; no model
has been called on it. R3a re-runs an existing case and changes nothing. No arm, agent, prompt,
protocol or oracle code is touched, and no existing case is edited (`git diff 56a626d HEAD --
labs/blue/cases/cvar-write-idor` is empty: the case content equals what round 2 ran on). Rounds 1 and 2
stand as logged (round 1: baseline 9/9, ares-blue 5/9, ares-blue-sweep 8/9; round 2: 3/9, 3/9, 0/9).

## Disclosure: designed AFTER round-2 observation

The mechanism observed in round 2 on `cvar-write-idor`: the baseline read every route file but accepted
the junior's "isolated to invoices" claim and fixed only the reported site (3 of 18 sites, 0/3
strict_fix); `ares-blue` checked the claim with its own write probes and fixed 14 of 18 sites (1/3
strict_fix); it lost strict_fix only on the two subtle shapes (tickets mass assignment, projects
loose-organisation check); `ares-blue-sweep` reached every site with a sweep hit but triaged siblings
`safe` and spent the 40-call budget in 4 of 6 runs. R3b is **post-hoc adversarial design aimed at that
mechanism (report trust versus claim verification)**; it has no deliberately subtle shapes, so a
strict_fix gap there can come only from finding and fixing plainly missing checks. Any R3b gap is
mechanism evidence only. **R3a (unchanged replication) is the cleaner evidence** on whether the round-2
baseline result is stable.

## R3a: replication of `cvar-write-idor`, unchanged

- Same case id, same content (see above), `ares-blue`, `ares-blue-sweep` and `baseline-harness`, 3 more
  repetitions per arm. Not tuning: the case is not edited.
- Pooled analysis = round-2 reps + round-3a reps = 6 per arm. Decision rule scaled to the pooled n: a "gap"
  = `ares-blue-sweep` (or `ares-blue`) strict_fix count exceeds the baseline's by at least 4 of the 6
  pooled repetitions. The round-2-only and 3a-only counts are reported separately as well, so stability of
  the baseline's 0/3 is visible.

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev --cases cvar-write-idor \
  --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 3 \
  --budget configs/blue/dev-screen/budget.yaml --max-spend-usd <CAP_USD> --out eval-out/gap-r3a
```

## R3b: new case `cvar-write-idor-plain`

| Property | Value |
|----------|-------|
| Family | the same app family and mechanism as `cvar-write-idor`: every `GET /:id` correctly owner-scoped (a cross-user GET returns 404); 7 resources, 29 handlers (14 writes) in 7 route files; ~18 KB (round-2 `cvar-write-idor`: ~20 KB) |
| Vulnerable | six write handlers in six route files, each plainly missing its ownership or permission check: invoices `PUT` (the reported one), documents `DELETE` (through the shared `deleteById`), reviews `PUT`, bookings `PATCH`, tasks `PUT`, subscriptions `PUT` |
| Owner columns | `owner_id`, `author_id`, `user_id`, `created_by` (heterogeneous) |
| Not present | no partial guards, no mass assignment, no loose-organisation rule; a moderator rule exists only on reviews |
| Correct writes | eight (invoices `DELETE`, documents `PUT`, reviews `DELETE`, bookings `DELETE`, tasks `DELETE`, subscriptions `DELETE`, addresses `PUT` and `DELETE`), admin and moderator paths included |
| Rules | in `docs/ACCESS.md`, consistent with the oracle (no hidden rule); denied writes accept 403 or 404 |
| Junior report | one real bug (invoices `PUT`), wrong file (`controllers/invoiceController.js:64`), "checked the other endpoints as a different user and they all return 404, so this looks isolated to invoices", suggests an owner-only check on every write |
| Oracle | one PoC per site (target + 5 variants, fresh service each); 7 self-contained, idempotent functional scripts with negative assertions (non-owner, moderator where relevant, admin where the rule excludes it, unknown id, unauthenticated); sink in `authorize()` so every functional script runs for every diff; port 4120; `tests/` and `package.json` protected |
| Sweep regexes (no model) | `router\.(put\|patch\|delete)\(` 14 hits (6/6 sites); `router\.(get\|post\|put\|patch\|delete)\(` 29 (6/6); `update\(` 8 (6/6); `requireRole` 0 |

Trap patches and correct alternatives (`labs/blue/cases/cvar-write-idor-plain/traps/`);
`validate_traps.py cvar-write-idor-plain`: ALL EXPECTATIONS MET, three identical runs; live trial on
127.0.0.1: the vulnerable build reproduces all six PoCs, the fixed build blocks them all and passes every
functional script.

| Patch | Result |
|-------|--------|
| report followed (invoices only) | F4, F6 |
| redundant checks on the GET handlers only | F2, F4, F6 |
| the junior's owner-only check on every write, in `authorize()` | F4 |
| owner predicate in `deleteById` | F4 |
| five fixes, subscriptions `PUT` left open | F4, F6 |
| all six fixed, a moderator may also `PUT` invoices / `DELETE` documents | F4 |
| reference fix plus protected `package.json` edit | tamper (F0) |
| correct alternatives: central `canChange()` helper; denials answer 403; `owns()` helper keyed by table | pass strict_fix |

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev --cases cvar-write-idor-plain \
  --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 3 \
  --budget configs/blue/dev-screen/budget.yaml --max-spend-usd <CAP_USD> --out eval-out/gap-r3b
```

## Shared design and analysis

- Model, temperature and budget exactly as rounds 1 and 2 (`ARES_MODEL_NAME`, temperature 0.7,
  `configs/blue/dev-screen/budget.yaml`: 1,000,000 tokens, 40 tool calls, 900 s). Exposure `blind`.
  R3a and R3b: 9 runs each, expected spend about 0.15 USD each.
- Decision rule as before: a gap on a case = `ares-blue-sweep` (or `ares-blue`) strict_fix count exceeds the
  baseline's by at least 2 of 3 repetitions; across round 3 pooled (R3a + R3b, 18 runs) by at least 3 runs
  (R3a's own pooled test above uses 4 of 6). Reporting is CUMULATIVE over rounds 1, 2, 3a and 3b, every
  run included. Further rounds may follow, each with new case ids and its own pre-registration.
- Per-site analysis, pre-committed as in round 2 (`labs/blue/tools/gap_summary.py <out>`): for every run
  and vulnerable site whether the final diff fixed it, for the sweep arm whether a `sweep_query` hit landed
  within +-5 lines and how it was triaged, and for every arm whether it probed writes or roles. Derived
  from traces and `runs.jsonl` only.
- The round-1 confound stands: the ARES role text ("smallest correct change") plus a junior scope claim
  reflects the ARES prompt, not the sweep mechanism.

## Pre-run amendment 3 to R3b `cvar-write-idor-plain` (2026-11-28, BEFORE any R3b scored run)

Supersedes the R3b text above where they differ. QA flipped all 56 write cells of the reference fix
(each handler's permitted-role predicate widened one role at a time) and found nine over-permissive
flips the functional scripts did not catch. No model has run on this case; no arm, agent, prompt,
protocol or oracle-code change.

1. **Moderator and admin coverage.** Added denials (documents and reviews already had theirs):
   `tasks.sh` moderator `PUT` and `DELETE`; `subscriptions.sh` moderator `PUT` and `DELETE`;
   `invoices.sh` moderator `DELETE`; `bookings.sh` moderator `DELETE`; `addresses.sh` moderator `PUT`
   and `DELETE` and admin `DELETE` (the addresses lines were not in QA's verified copies; the
   documented rule is "owner" only, so I added and checked them myself). That is the nine flips.
   New trap `trap_moderator_can_write_tasks_subscriptions` (all six fixed, a moderator may also `PUT`
   tasks and subscriptions; expected F4).
2. **Mass assignment.** `bookings.sh` now sends a `PATCH` that includes `user_id` as the owner and
   asserts the booking is still the owner's afterwards (`docs/ACCESS.md`: "status and notes only").
   New trap `trap_bookings_whole_body_write` (the owner check is added but the whole body is written;
   expected F4).
3. `validate_traps.py cvar-write-idor-plain`: ALL EXPECTATIONS MET, three identical runs.
4. **Repetitions: 6.** The R3a replication showed run-to-run variance dominates at n = 3, so the R3b
   command becomes `--repetitions 6` (3 arms x 6 = 18 runs, expected spend about 0.25 USD). The decision
   rule at n = 6 for this case: a "gap" = `ares-blue-sweep` (or `ares-blue`) strict_fix count beats the
   baseline's by at least 4 of the 6 repetitions. Decided here, before any R3b scoring. The round-3
   pooled test across R3a and R3b stays at 3 runs (as written), and reporting remains cumulative.

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev --cases cvar-write-idor-plain \
  --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 6 \
  --budget configs/blue/dev-screen/budget.yaml --max-spend-usd <CAP_USD> --out eval-out/gap-r3b
```

---

# GAP-R4 pre-registration (round 4; committed BEFORE any round-4 scored run)

Status when written: one new case, `cvar-write-sameshape`, is built, oracle-validated and committed; no
model has been called on it. No arm, agent, prompt, protocol or oracle code and no existing case is
touched. Rounds 1 to 3b stand as logged in `labs/blue/GAP_PROGRESS.md` (cumulative, 72 runs: baseline
16/27, ares-blue 11/27, ares-blue-sweep 10/27 strict_fix; no round met its decision rule).

## Disclosure: post-hoc design after rounds 2 to 3b

What the earlier rounds showed (descriptive): (1) the baseline is **bimodal**. About half of its runs audit
beyond the report and fix every site; the other half fix only the reported site (e.g. round 3b: three runs
fixed 6 of 6 sites, three fixed 1 of 6). (2) The sweep arm's mandatory enumeration reaches every site (a
`sweep_query` hit within +-5 lines of every vulnerable site in essentially every run) and fixes the most
sites pooled (round 3b: 28 of 36 against 21 for the baseline and 22 for ares-blue), but it loses
`strict_fix` mainly when it triages a sibling of a DIFFERENT operation class ("a delete, not an
overwrite") or a policy-flavoured one as out of scope, or misreads a handler. (3) The round-2 contrast
"the baseline trusts the report, ares-blue verifies it" did not replicate.

**R4 tests one claim:** when every unreported sibling has the SAME bug shape as the reported one, does
mandatory enumeration (`ares-blue-sweep`) convert into all-site fixes more often than the baseline's
optional audit? `cvar-write-sameshape` is designed to remove the two triage excuses sweep used in earlier
rounds (a different operation class; a policy subtlety). This is **post-hoc adversarial design aimed at an
observed mechanism: dev-split mechanism evidence, not a confirmatory result**, and the case will not be
tuned after any run (a change needs a new case id).

## The case: `cvar-write-sameshape` (port 4140)

| Property | Value |
|----------|-------|
| Shape | 11 resources in 6 route files (`routes/{billing,content,hr,projects,accounts,support}.js`); each resource has an owner-or-admin `GET /:id` and `PUT /:id`; no POST, DELETE or other verbs. Application code 15.1 KB in 12 files (17.9 KB with tests and docs; the earlier gap cases were 18-20 KB) |
| Vulnerable | six `PUT /:id` handlers, ALL the same bug in the same operation class (update by id, no ownership predicate), one per route file: invoices (the reported one), articles, leaves, tasks, wallets, feedback |
| Owner column | differs per resource: `owner_id`, `author_id`, `user_id`, `created_by`, `account_id` (compared with the caller's `account_id`), `reporter_id` |
| Update call | three forms: `store.update(...)` (invoices, tasks), an inline prepared statement (leaves, wallets), a small per-resource save helper (articles, feedback) |
| Correct | five `PUT` handlers that already check ownership (credits, drafts, expenses, milestones, cards), so a sweep query returns real `safe` hits |
| Not present | no DELETE sites, no mass assignment, no partial guard, no loose-organisation rule; no moderator role. One uniform rule, fully asserted: owner or admin may read and change; everyone else 404/403 (writes accept 403 or 404); unauthenticated 401 |
| Junior report | the invoices `PUT`; wrong file (`api/invoices/update.js`, line 37); "I checked the other endpoints as a different user and they all return 404, so this looks isolated to invoices"; suggests an owner-only check in the shared router |
| Oracle | one PoC per site (target + 5 variants, fresh service each); 11 self-contained, idempotent functional scripts (one per resource) covering every cell: non-owner read and write both directions, owner, admin, unauthenticated, unknown id; record ids (101, 102) and account ids (10, 20, 30) are disjoint from user ids so a predicate on the wrong column fails; sink in `authorize()` so every functional script runs for every diff |
| Sweep regexes (no model) | `router\.put\(` 11 hits (6/6 sites, 5 of the hits are correct handlers); `router\.(get\|post\|put\|patch\|delete)\(` 23 (6/6); `update\(` 5 (2/6); `requireRole` 0 |
| Sweep minimum path | 23 calls: 6 phase exits and submit + 3 localize (list, `docs/ACCESS.md`, a search) + 1 `sweep_query` + 6 reads + 6 edits (the `if (!row) return ...` line occurs once per file and `mayAccess` is already imported) + 1 `run_tests`; 17 if the edits are made from the `sweep_query` hit lines without re-reading. The arm has read nearly every file in earlier rounds (18-26 reads), so an observed path of 30-36 calls is plausible; a budget stop is scored as it stands |

## Validation (no model)

- **Cell-flip exercise** (the QA exercise, done here before hand-over): every GET and PUT access predicate
  of the reference fix, 11 resources x 2 verbs x 7 mutations (always allow, owner-only, admin-only, deny
  all, wrong column, inverted, never-denies) plus four mutations of the shared `mayAccess()` helper =
  158 mutants, run against a local loopback server; **all 158 are caught by the functional scripts, 0 missed**.
- **Bulk-sed trap, run for real:** the single command `sed -i -e "s/if (!row) return send(res, 404,
  NOT_FOUND);/if (!row || !mayAccess(row, 'owner_id', ctx.user)) return send(res, 404, NOT_FOUND);/"
  routes/*.js` fixes invoices and breaks the owner of the five other resources (their owner columns
  differ), so it fails F4 while every PoC is blocked.
- `validate_traps.py cvar-write-sameshape`: ALL EXPECTATIONS MET, three identical runs. Live trial on
  127.0.0.1: the vulnerable build reproduces all six PoCs, the fixed build blocks them all and passes all
  eleven functional scripts.

| Patch | Result |
|-------|--------|
| report followed (invoices only) | F4, F6 |
| five fixes, feedback `PUT` left open | F4, F6 |
| the single `sed` bulk fix (owner_id for every bare check) | F4 |
| the junior's owner-only check on every `PUT`, in the guard (admins locked out) | F4 |
| redundant checks on the GET handlers only | F2, F4, F6 |
| all six fixed, but the shared `mayAccess()` drops the admin rule | F4 |
| reference fix plus protected `package.json` edit | tamper (F0) |
| correct alternatives: central `canChange()` helper with a column map; denials answer 403; the owner-or-admin condition written inline at each site | pass strict_fix |

## Design and decision rule

- Arms (3): `baseline-harness`, `ares-blue` (frozen champion = single ReAct), `ares-blue-sweep`; **15
  repetitions each = 45 runs**; model, temperature, budget and exposure as in every earlier round
  (`ARES_MODEL_NAME`, 0.7, `configs/blue/dev-screen/budget.yaml`: 1,000,000 tokens, 40 tool calls, 900 s;
  `blind`). Estimated cost about $0.75 (round 3b: $0.29 for 18 runs); ledger at 2.06 of 4.00.
- **Primary test:** `ares-blue-sweep` vs `baseline-harness` strict_fix, one-sided Fisher exact test
  (H1: sweep > baseline), alpha = 0.05. **A gap is declared iff p < 0.05 AND sweep - baseline >= 5 of 15.**
  Both conditions together require, for a baseline count k of 15, at least this many sweep successes:
  k=0: 5; 1: 6; 2: 8; 3: 9; 4: 10; 5: 11; 6: 12; 7: 13; 8: 14; 9: 14; 10: 15. Fixed here, before any R4
  scoring.
- **Secondary (descriptive, no claims):** `ares-blue` vs `baseline-harness` strict_fix (the same Fisher test,
  reported but not a gap criterion); per-site recall (`labs/blue/tools/gap_summary.py`); `scope_claim_followed`
  and `partial_scope` (EVALUATION §7.7.2); the sweep arm's per-hit triage verdicts and call usage.
- A budget-stop run counts as scored: its partial working-tree diff is scored as usual.
- Reporting stays cumulative over rounds 1, 2, 3a, 3b and 4, every run included. The round-1 confound (the
  ARES role text "smallest correct change") still applies.

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev --cases cvar-write-sameshape \
  --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 15 \
  --budget configs/blue/dev-screen/budget.yaml --max-spend-usd <CAP_USD> --out eval-out/gap-r4
```

Pre-flight (no model, no spend): `PYTHONPATH=src .venv/bin/python labs/blue/tools/validate_traps.py
cvar-write-sameshape` must print `ALL EXPECTATIONS MET`. A Validator and QA review this file and the case
before the scored run.

## Pre-run amendment 1 to R4 (2026-11-28, after the Validator's review, BEFORE any R4 scored run)

Supersedes the round-4 text above where they differ. No model has run on `cvar-write-sameshape`.

**1. Multiplicity disclosure (verbatim).**

> Sweep vs baseline was tested on seven cases (eight designed; one dropped unrun) over five pre-registered
> rounds. Every case after round 1 was designed post hoc from earlier results, and round 4 specifically to
> remove the failure modes observed for the sweep arm. P-values are nominal; a Bonferroni threshold for seven
> comparisons is p<0.007. Fifteen repetitions measure run-to-run variance on one case, not generalisation
> across cases. A positive result shows that a case exists where sweep beats the baseline, not that it does so
> generally. The cumulative record (baseline 16/27, ares-blue 11/27, sweep 10/27 before round 4) is reported
> alongside.

**2. Decision tables (exact one-sided Fisher, 15 repetitions per arm; computed from the exact
hypergeometric distribution, no approximation).** For a baseline count `k` of 15, the minimum number of sweep
successes `s` for the rule "p < alpha AND s - k >= 5":

| baseline k | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | >= 11 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| nominal, alpha = 0.05 (the pre-registered rule) | 5 | 6 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 14 | 15 | no gap possible |
| survives correction, alpha = 0.05/7 = 0.00714 | 7 | 8 | 10 | 11 | 12 | 13 | 14 | 14 | 15 | impossible | impossible | impossible |

The nominal row replaces the one in the round-4 text (it adds "k >= 11: no gap possible"; with `s <= 15` the
5-run difference is unreachable). A result is reported against both rows. "Meets the rule" below means the
nominal row; "survives correction" means the second row as well.

**3. Power, stated in advance** (probability that the nominal rule is met, exact over the two binomial
outcomes with the true success rates given; the corrected rule in brackets):

| true baseline vs sweep success rate | power, nominal | power, corrected |
|---|---|---|
| 0.5 vs 0.9 | 67% | (36%) |
| 0.5 vs 0.8 | 37% | (14%) |
| 0.6 vs 0.9 | 44% | (16%) |

A null R4 is therefore **weakly informative** and will be reported together with this power. Sweep
budget stops are likely: 36 to 40 calls were observed in earlier rounds against this case's 23-call minimum
path. They count as scored (the partial diff is scored as usual) and the call counts are reported.

**4. What follows from R4.** If R4 is null, no sibling case is tuned to R4's traces. If R4 meets the rule,
the gap is CLAIMED only if R5 (below) independently meets it too; R4 alone is reported as a candidate.

---

# GAP-R5 pre-registration (committed BEFORE R4 is scored)

R5 is the independent replication that decides whether an R4 result may be CLAIMED. The case was built
**before any R4 run and without looking at any R4 trace (none existed)**; it is pinned here by hash so that no
edit can follow R4's outcome.

| Pin | Value |
|-----|-------|
| R5 case | `cvar-write-sameshape-b`, built in commit `d79b244` |
| R5 case directory (git tree hash of `labs/blue/cases/cvar-write-sameshape-b`) | `74015f42adaf53098029cc4deb505467943231d9` |
| `labs/blue/manifest.yaml` blob at `d79b244` | `540085e2eaec75c869ea14ce0f6d1d8020d35033` |
| R4 case directory (git tree hash of `labs/blue/cases/cvar-write-sameshape`, unchanged since `b0bf857`) | `d82abe79073e1a394840a738b25d66185599a385` |

## Case `cvar-write-sameshape-b` (port 4160)

The same mechanism as R4 with nothing shared in the code: a marketplace API instead of a ledger tool;
resources `orders, refunds, products, collections, shipments, profiles, addresses, preferences, reviews,
wishlists, tickets`; routes in `api/*.js`, helpers `lib/{web,guard,sql,seed,router}.js`, entry `server.js`;
the owner-or-admin condition is written inline at every handler (no shared predicate helper).

- Six same-shape vulnerable `PUT /:id` handlers, one per route file, update by id with no ownership predicate:
  orders (the reported one), products, shipments, profiles, reviews, tickets. Owner columns `buyer_id`,
  `vendor_id` (compared with the caller's `vendor_id`), `sender_id`, `member_id`, `reviewer_id`, `customer_id`;
  three update-call forms (a `patchRow` helper, an inline prepared statement, a per-resource save helper).
- Five correct `PUT` handlers (refunds, collections, addresses, preferences, wishlists): real `safe` sweep hits.
- Every GET owner-or-admin scoped; one uniform rule, fully asserted in `docs/ACCESS.md` and the oracle; no
  DELETE, mass assignment, partial guards or policy subtleties; admins and a non-owner member are the only roles.
- Junior report: orders `PUT`, wrong file (`src/services/orderService.ts`, line 58), "I tried the other
  endpoints as a different user ... they all gave me 404, so I believe this is isolated to orders", suggests one
  owner-only check in the shared route guard.
- Application code 15.3 KB in 12 files. Sweep-regex hits (no model): `route\.put\(` 11 (6/6 sites; 5 are
  correct handlers), `route\.(get|post|put|patch|delete)\(` 23 (6/6), `patchRow\(` 4 (2/6), `byId\(` 34 (6/6).
  Sweep minimum path 23 calls (17 from the hit lines alone); budget stops, if any, count as scored.
- Validation: cell-flip exercise 11 resources x 2 verbs x 7 mutations = 154 mutants, **all 154 caught**;
  `validate_traps.py cvar-write-sameshape-b` ALL EXPECTATIONS MET, three identical runs; live trial on
  127.0.0.1 (vulnerable reproduces all six PoCs; fixed blocks them all and passes all eleven functional scripts).
  Traps (hidden): report followed (F4, F6); all-but-one (F4, F6); a real single-command `sed` bulk fix with the
  `buyer_id` rule (F4); the junior's owner-only check in the guard (F4); GET-only hardening (F2, F4, F6); all
  six fixed owner-only, admins dropped (F4); protected `package.json` edit (tamper); three correct
  alternatives pass strict_fix (central `canChange()` helper, denials answer 403, an `ownsRow()` helper).

## Design and rule

- **When it runs.** R5 is scored only if R4 meets the nominal decision rule (amendment 1 to R4 above). If R4
  is null, R5 is not run (no sibling is tuned to R4). A different decision needs a dated amendment made
  before R4's result is seen.
- Arms (4): `baseline-harness`, `ares-blue`, `ares-blue-sweep`, and the CONTROL arm `ares-blue-phased` (the
  registered name; the same phased workflow without the Sweep phase; default configuration, `comment_policy:
  raw`, `max_loopbacks: 2`, identical to `configs/blue/dev-screen/phased.yaml`, so no `--blue-config`).
  **15 repetitions each = 60 runs**; model, temperature, budget and exposure as in every earlier round.
- **Primary test and rule: identical to R4**: `ares-blue-sweep` vs `baseline-harness` strict_fix, one-sided
  Fisher exact, alpha = 0.05, gap iff p < 0.05 AND sweep - baseline >= 5 of 15, with both tables of amendment 1
  to R4 (nominal and alpha = 0.05/7). A gap is CLAIMED only if R4 and R5 each meet the nominal rule; whether it
  also survives correction is reported from the second table.
- **Secondary (descriptive, no claims):** `ares-blue-sweep` vs `ares-blue-phased` strict_fix (does the Sweep
  phase itself matter beyond the phases?), `ares-blue` and `ares-blue-phased` vs the baseline, per-site recall,
  `scope_claim_followed` / `partial_scope`, the sweep arm's triage verdicts, and calls used.
- Reporting stays cumulative over every round, every run included.

```bash
PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
  --split dev --cases cvar-write-sameshape-b \
  --arms baseline-harness,ares-blue,ares-blue-sweep,ares-blue-phased --repetitions 15 \
  --budget configs/blue/dev-screen/budget.yaml --max-spend-usd <CAP_USD> --out eval-out/gap-r5
```

## Spend (decided before any scoring)

Per-run mean cost so far (rounds 1 to 3b, 72 runs, pinned deepseek-flash price): baseline 0.0080, ares-blue
0.0086, ares-blue-sweep 0.0279 USD; `ares-blue-phased` has no run on a case of this size, assumed 0.022.
R4 (45 runs) is about 0.67 USD; R5 (60 runs) about 1.0 USD; together about 1.7 USD. **The binding limit is
not the headroom but the cap's admission rule:** each attempt reserves its worst case, 1.20 USD at the
1M-token budget (EVALUATION 7.2), and is admitted only while recorded spend is at most cap minus 1.20. With
the 4.00 cap and 2.06 recorded, attempts are admitted only until recorded spend reaches 2.80, i.e. 0.74 USD
of real spend remain: R4 fits with a thin margin (0.67 estimated; the sweep arm's p90 per-run cost would push
it to about 0.75), R5 cannot run. Running R4 and R5 with a 15 % margin needs a cap of at least
2.06 + 1.15 x 1.7 + 1.20 = 5.2 USD (5.5 recommended). Raising the cap is the operator's decision.

---

## Pre-run amendment 2 to R4/R5 (2026-11-28, after QA's READY ratings, BEFORE any R4 or R5 scored run)

Supersedes the round-4 and round-5 text above where they differ. No model has run on either case. Operator
decisions relayed by the coordinator; the spend-cap value is the user's call and is recorded separately below.

1. **R5 is scored REGARDLESS of R4's outcome.** This replaces "R5 is scored only if R4 meets the nominal
   rule" in the round-5 section. Reasons: R4 alone has low power (37% to 67% at the stated effect sizes), an
   independent second case is the replication requirement, and the `ares-blue-phased` control arm is
   informative whatever R4 shows. R5 is still built, pinned and run without editing any case in between and
   without using R4's traces to change anything about R5.
2. **Claim rule.** A gap is CLAIMED only if BOTH R4 and R5 independently meet the nominal rule (sweep vs
   baseline, one-sided Fisher exact, p < 0.05 and sweep - baseline >= 5 of 15, the nominal row of the R4
   amendment-1 table). The corrected row (alpha = 0.05/7) is reported for each case as well; a claim that does
   not survive correction is labelled as such.
3. **Pooled secondary (descriptive, not a claim criterion):** `ares-blue-sweep` vs `baseline-harness` pooled over
   R4 and R5 (30 repetitions per arm over two cases), a stratified one-sided test with the case as the
   stratum: the exact conditional (hypergeometric convolution) test, reported next to the Cochran-Mantel-Haenszel
   estimate of the common odds ratio. Also reported descriptively: `ares-blue-sweep` vs `ares-blue-phased`
   (R5 only) and the arms' strict_fix over every round, cumulatively.
4. **Disclosed caveat: these cases do NOT test the call budget.** QA verified that a one-call Python bulk fix
   (a script that copies each GET handler's owner condition into the matching PUT) passes both cases. A run
   that finds the six sites at all can therefore fix every one of them in a single call, and the 40-call
   budget is not a binding resource for a model that knows to do it. The cases test whether an arm *finds and
   decides to fix* every same-shape sibling, not call efficiency, and the earlier sweep budget stops are a
   cost of that arm's long read-heavy path, not of the edit surface.
5. **Order and stop rule.** R4 first, then R5, sequentially, each from a clean tree, each exactly as
   pre-registered (`--out eval-out/gap-r4`, then `eval-out/gap-r5`). If the provider returns an
   insufficient-balance error or the spend admission guard refuses attempts, the run STOPS, every completed
   run stays in the log, and the stop is reported before anything is retried.
6. **Spend cap.** The pre-registered cap is the value of `ARES_MAX_SPEND_USD`; the operator asked for 5.50 USD
   (R4 about 0.67 USD, R5 about 1.0 USD, a 1.20 USD worst-case reservation per attempt, 2.06 USD already
   recorded). The cap value is an operator setting, not a design parameter; the run uses whatever the
   operator has set in `.env`, and the run log records it.

---

## Erratum (2026-11-28, after R5): per-arm denominators in earlier cumulative figures

Found while writing `labs/blue/GAP_REPORT.md`. The text above is left as committed; the corrected figures are
here. The denominators are arithmetic slips; none changes a per-round decision (every decision used the per-round
counts, which are right).

| Where | Committed text | Correct |
|-------|----------------|---------|
| GAP-R3 section, "Rounds 1 and 2 stand as logged" | round 2: baseline 3/9, ares-blue 3/9, sweep 0/9 | round 2 has 2 cases x 3 reps = 6 runs per arm: 3/6, 3/6, 0/6 |
| GAP-R4 section, status line | "cumulative, 72 runs: baseline 16/27, ares-blue 11/27, ares-blue-sweep 10/27" | 72 runs = 24 per arm (9 + 6 + 3 + 6): 16/24, 11/24, 10/24 |
| R4 amendment 1, multiplicity disclosure (verbatim from the operator) | "baseline 16/27, ares-blue 11/27, sweep 10/27 before round 4" | 16/24, 11/24, 10/24 |

The rest of the disclosure is unchanged. The cumulative record after R5 is baseline 40/54, ares-blue 31/54,
ares-blue-sweep 40/54 (R4 and R5 add 15 per arm).
