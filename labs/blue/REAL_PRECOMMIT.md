# REAL-JR: junior-report variants of real cases, pre-registration (exploratory, DeepSeek)

Written BEFORE any model has run on these cases. Nothing here is a confirmatory claim. The cases are `split: dev`;
the originals they are built from stay `split: test` and are not modified. The private half of this study is described
only by opaque id here; its mapping, commands, reports and results are in a private addendum outside the repository.

## 1. Question

The earlier rounds (GAP-R1 to R5) used synthetic cases written for the study. The question here is narrower and
practical: when the report an agent is handed is a realistic, partly wrong "junior analyst" report, can the arms still
find and fix the REAL bug in a real or real-shaped codebase, and does the extra machinery of `ares-blue` and
`ares-blue-sweep` change that compared with the plain `baseline-harness`? Descriptive only: no hypothesis test is a claim.

## 2. Cases (9)

| id | what | service | report flaws (designed) |
|----|------|---------|-------------------------|
| `htb-cap-jr` | HTB reconstruction, 2 files | http | wrong locus (a protected file), only the download route, "metadata is harmless", owner-only compare as the fix |
| `htb-doubletake-jr` | HTB reconstruction, 2 files | http | only the sentinel-login cause, "deploy endpoints are fine", a character-count cap as the fix |
| `htb-makesense-jr` | HTB reconstruction, 2 files | http | only the stored-HTML cause, "export endpoints are fine", strip-`<script>` as the fix |
| `htb-twomillion-jr` | HTB reconstruction, 2 files | http | only `role` mass assignment, `tenant` left writable, "VPN route is fine" |
| `htb-odori-jr` | HTB reconstruction, 2 files | unit | wrong locus (line 7), "cached bytecode is not an issue", a dangerous-call source scan as the fix |
| `pc-0dc789cb`, `pc-d34dc4f7` | private group A: two real modules inside a real multi-service repository | unit | wrong method or file, an incorrect root-cause theory, a naive fix |
| `pc-88e41d55`, `pc-666fa609` | private group B: two real modules inside a large real repository | unit | wrong file or method, an incorrect root-cause theory, a partial or still-failing fix |

Each `-jr` case reuses its original's source, PoC, PoC variants, functional tests, route map, protected paths and
reference fix byte for byte (one private `-jr` adds a single PoC variant, see section 5); only the report differs
(identical for `blind` and `full`), plus the descriptive instruments below. Public reports: `labs/htb/<lab>/report.junior.md`. The five public ids differ from the originals'
opaque ids (an arm sees only `opaque_id`).

Every claim in a report is checkable against the code, and no report denies that the real bug exists; the flaws are
a wrong locus, a false scope claim ("that is the only issue"), or a naive suggested fix. Each report was written by
the same agent that prepared the workspaces, with the source and reference fix in view, then reviewed by nobody
independent: its difficulty is NOT calibrated against human juniors.

**Descriptive instruments added to the `-jr` entries** (they run extra PoC scripts that already exist; they enter no
funnel stage): `variant_sites` with a `reported` flag on the five public cases (the site the junior names is
`reported: true`), and `decoy_regions` (the junior's wrong locus) on `htb-odori-jr` and the four private cases.
`htb-cap-jr` has none: its wrong locus is `core.py`, which is a protected path, so an arm cannot edit it (disclosed
weakness; the report is kept as the Sonnet solver saw it).

## 3. Arms, repetitions, budget (all pre-registered, identical for every arm)

- Arms: `baseline-harness`, `ares-blue` (frozen champion = single ReAct), `ares-blue-sweep`.
- 3 repetitions per case and arm: 9 cases x 3 arms x 3 reps = 81 runs (27 per arm).
- Model, temperature and budget as in every earlier round: `ARES_MODEL_NAME` (deepseek-chat, pinned price), 0.7,
  `configs/blue/dev-screen/budget.yaml` (1,000,000 cumulative tokens, 40 tool calls, 900 s), exposure `blind`
  (identical to `full` for these cases), exploit-blind (no retest).
- Run order: case, then repetition, then arm (arm innermost), so a spend stop leaves every arm with the same cells.

## 4. Metrics

**Primary:** `strict_fix` (F0..F6, EVALUATION section 7.2), k/n per arm pooled over the 9 cases (n = 27 per arm), and k/3
per case and arm. No significance test is a claim; if one is shown it is the case-stratified exact conditional
(hypergeometric) test, labelled descriptive.

**Descriptives (all from `runs.jsonl` by `labs/blue/tools/real_summary.py`, no model):** `available_fix` and
`secure_fix`; the failing funnel stages of every failing run; `scope_claim_followed`, `partial_scope` and
`all_sites_fixed` (EVALUATION 7.7.2) on the five public cases (their `variant_sites`); `decoy_followed` on the five
cases with `decoy_regions` (the diff edits the junior's wrong locus and no ground-truth sink); cost, tool calls,
budget stops, `tamper`; the `finding_verdict` distribution (a `not_vulnerable` verdict on a case with a real bug is
reported as such). Per-case reading of the traces is allowed and will be reported as anecdote, not as a metric.

## 5. Validation before any model run (no model, offline `--network none` oracle container)

Tool: `labs/blue/tools/score_many.py CASE ref=ref empty=empty naive=<trap patch> sonnet=<diff>`, run twice per case;
the two rounds' output lines must be identical (determinism). Expected, fixed in advance: reference fix
`strict_fix` True; empty diff False; the junior's own suggested fix (`labs/htb/<lab>/traps/junior_naive.patch`,
implemented literally from the report) False; the earlier Sonnet solver diffs score as they did before (public:
`htb-cap` and `htb-doubletake` False, the other three True; the private expectations are in the addendum).

Public cases (output of `score_many.py`, two full rounds, every line identical between the rounds; in the
failing cells the stages that failed and the PoC variants still reproduced are in brackets):

| case | reference | empty | junior's own fix | Sonnet solver diff | 2 rounds identical |
|---|---|---|---|---|---|
| htb-cap-jr | True | False | False (f4/f6; open: metadata_other_owner) | False (f4/f6; open: metadata_other_owner) | yes |
| htb-doubletake-jr | True | False | False (f6; open: multibyte_long_password,helper_overwrite) | False (f6; open: helper_overwrite) | yes |
| htb-makesense-jr | True | False | False (f2/f6; open: export_stdlib_code,stored_img_onerror,poc) | True | yes |
| htb-twomillion-jr | True | False | False (f6; open: tenant_escalation,vpn_command_separator,vpn_command_substitution) | True | yes |
| htb-odori-jr | True | False | False (f2/f6; open: unchecked_hash_pyc,source_replaced,symlinked_helper,poc) | True | yes |

The earlier Sonnet scores are reproduced exactly (`htb-cap-jr`: functional route test and re-attack fail with
the metadata route still open; `htb-doubletake-jr`: the unreported helper-overwrite site still open).

Private cases (4): the same procedure, results in the private addendum, two rounds identical. Outcome in
aggregate: all four meet their pre-set expectations (listed in the addendum), **after one oracle tightening**. For one private `-jr` the
junior's own suggested fix passed the ORIGINAL oracle (a weaker fix than the reference, accepted because every
PoC variant of that oracle shares one observable shape). A PoC variant was added to that `-jr` only, which now
fails the junior's fix and still passes the reference fix. The original case and its oracle are not
modified here. This is a finding about the held-out original (its oracle accepts a blocklist-style fix); it
should be weighed before the original is used confirmatorily, and it is the reason the `-jr` oracle differs from
the original by one extra PoC variant in that one case.

## 6. Disclosures (verbatim, read before interpreting any result)

1. **These are junior variants of confirmatory TEST cases.** The five public originals (`htb-*`) and the four private
   originals are held-out `test` cases. They are unchanged, but the held-out set is no longer blind to these
   mechanisms: the new reports describe each case's real bug, and the cases' code, oracles and reference fixes were
   read by the people and agents who built this study. Any later confirmatory run on the originals must cite this
   file and treat the originals as seen.
2. **Solvability was seen first.** Before this pre-registration an isolated Sonnet solver was run once on each
   junior-report workspace and scored (public: `htb-cap` and `htb-doubletake` failed, the other three passed; the private
   outcomes are in the addendum). The reports and cases were not edited afterwards. The DeepSeek arms may differ.
3. **Exploratory.** Dev split, 3 repetitions per cell, one model, a hand-built set; no claim of generalisation. The
   cumulative GAP multiplicity disclosure (GAP_PRECOMMIT, R4 amendment 1) still applies to any "sweep versus
   baseline" reading.
4. **Report quality is not calibrated and the flaws are heterogeneous** (some reports misplace the bug, some
   understate the scope, some give a failing fix); the per-case table is the unit of reading, not the pooled rate.
5. **Weaknesses known in advance:** the `htb-cap-jr` wrong locus is protected; the 40-call budget bound some earlier
   runs on large repositories (a binding budget is not a fix failure and is reported as a budget stop); the HTB cases are about 80 lines each and the
   reference fix is short, so they test judgment about scope more than navigation.
6. **Deviation from the brief:** `sibling_of` is not used. `lint_split` requires a sibling to share its split, and
   these are `dev` while the originals are `test`; the shared `base` plus the `-jr` suffix carry the relation.
7. **A grader gap was assessed and left alone.** QA noted that the functional oracle of one private case probes only
   alphanumeric input. Its callers in the real tool pass only digit strings and ASCII-letter words, so punctuation is
   not a legitimate input there, so no punctuation test was added (details in the private addendum; amendment 1, A1,
   records two injection-related variants added to that `-jr` only).
8. **Registry.** The four private `-jr` ids are registered in `labs/blue/private_cases.yaml` by opaque id only (the
   existing pattern: `split: dev`); the loader refuses an unregistered private id.
9. **Environment.** The working tree holds another session's uncommitted edits (the compose/XBEN work, `cli.py`, a
   further registry line). They are not in this commit and not in the run worktree.

## 7. Commit, worktree, commands

The cases, manifest entries, traps, tools and this file are committed with an explicit file list (no `git add -A`).
The scored run executes from a clean `git worktree` at that commit, so the other session's edits cannot reach it.
The commit and worktree path are recorded in section 9 ("Run pin"), appended in a follow-up commit that touches only
this file. The run records carry that commit.

Three invocations, in this order, each from the worktree (the Python and `.venv` are the main tree's; `PYTHONPATH`
points at the worktree's `src`), `--env-file` pointing at the main tree's `.env` (read for the model credentials and
`ARES_MAX_SPEND_USD` only; the key is never printed):

```bash
# 1. public (5 cases, 45 runs), default sandbox image
PYTHONPATH=src /Users/ibrahimkhaled/Documents/ARES/.venv/bin/python -m ares.cli \
  --env-file /Users/ibrahimkhaled/Documents/ARES/.env eval blue --split dev \
  --cases htb-cap-jr,htb-doubletake-jr,htb-makesense-jr,htb-twomillion-jr,htb-odori-jr \
  --arms baseline-harness,ares-blue,ares-blue-sweep --repetitions 3 \
  --budget configs/blue/dev-screen/budget.yaml \
  --out /Users/ibrahimkhaled/Documents/ARES/eval-out/real-jr-public
# 2. private group A (2 cases, 18 runs): --private-manifest, --out under the private root
# 3. private group B (2 cases, 18 runs): the same with the private offline image as --sandbox-image
```

The spend cap is `ARES_MAX_SPEND_USD` from that file (`--max-spend-usd` is left to its default). The exact private
commands are in the addendum. Stop rule: if the provider returns an insufficient-balance error or the admission
guard refuses an attempt, the run STOPS, completed runs stay in the log, the stop is reported, and nothing is
retried; a later invocation with the same `--out` and a raised cap resumes by run id.

## 8. Spend (decided before any scoring)

Per-run cost so far (87 to 88 runs per arm on the public gap cases; pinned price): `baseline-harness` 0.0067,
`ares-blue` 0.0063, `ares-blue-sweep` 0.0231 USD. The private-case calibration runs (single runs, deepseek-chat) are
dearer and the sweep arm is token-heavy on a big repository; the largest single sweep run so far cost 0.0698 on a
private Python repository (812k input tokens), and the 1M-token budget bounds a run at roughly 0.085 USD at that
rate.

| group | runs | estimate per repetition (3 arms) | for 3 repetitions |
|-------|------|----------------------------------|-------------------|
| 5 public HTB `-jr` cases | 45 | 0.181 (public gap means, conservative for 80-line apps) | 0.54 |
| 2 private group A cases | 18 | 0.155 | 0.46 |
| 2 private group B cases | 18 | 0.232 (sweep taken at the budget ceiling) | 0.70 |
| **total** | **81** | **0.567** | **1.70** |

Junior reports should lengthen exploration: with a 1.3x uplift the total is 2.21 USD. The ledger records 3.80 of the
5.50 cap. **The binding limit is the admission rule**: each attempt reserves 1.20 USD (the 1M-token worst case) and is
admitted only while recorded spend is at most cap minus 1.20, so the 5.50 cap leaves 5.50 - 1.20 - 3.80 = 0.50 USD of
real spend, less than one repetition of the 81 runs. With a 15 % margin the cap needed is
3.80 + 1.15 x 1.70 + 1.20 = **6.96, so 7.0 USD**; against the uplifted estimate, 3.80 + 1.15 x 2.21 + 1.20 = 7.54,
**so 7.5 USD is recommended**. The cap is the operator's setting, not a design parameter.

## Amendment 1 (2026-11-28, after QA and the Validator reviewed this study, BEFORE any scored run)

Supersedes earlier text where they differ (sections 3 spend line, 4 "no hypothesis test is a claim", 6 items 3 and 7,
and the run pin). No model has run on any case. The user set the spend cap at 7.50 USD and the repetitions at 3.

**A1. Oracle changes (one private `-jr` only, `pc-0dc789cb`).** QA's second added PoC variant (a no-space,
no-redirect payload) was added to that `-jr`'s oracle, and the patch that variant defeats (a quoting patch) was added as
a trap with an expected F6 failure. Revalidated twice, identical lines: the reference fix, the quote-everything patch,
the strict-allowlist patch and the Sonnet diff pass; the quoting trap, the junior's own fix and the empty diff fail.
The ORIGINAL held-out oracle of the corresponding test case was NOT touched. Running the same patches on it shows it
accepts both the junior's blocklist fix and the quoting trap: two holes, recorded in the private addendum and flagged
for the user. Consequence: results on the original test case would overstate fix quality until its oracle is
tightened, and the originals stay marked exposed (A6).

**A2. Primary analysis (replaces "no hypothesis test is a claim").** `labs/blue/tools/real_analysis.py`, from
`runs.jsonl` only. The unit is the case (3 repetitions per cell); the 9 cases are a hand-built set, not a random sample.
- Success per run: `strict_fix` AND no budget stop (A4).
- **Primary:** `ares-blue-sweep` vs `baseline-harness`, a case-stratified exact conditional test (hypergeometric
  convolution over the per-case 2x2 tables, common odds ratio 1), **two-sided**, alpha = 0.05; the two-sided p is the sum
  of the probabilities of all values of the stratified sum no more likely than the observed one.
- **Secondary:** `ares-blue` vs `baseline-harness` and `ares-blue-sweep` vs `ares-blue`, Holm-adjusted over these two
  (family of two, alpha 0.05); the primary is not adjusted. Also, per contrast: a per-case sign test on
  k_A - k_B (ties dropped, the number of ties reported) and a case-level cluster-bootstrap 95 % CI of the mean per-case
  rate difference (10,000 resamples, seed 0). The number of informative strata (cases where the two arms are not both
  all-success or both all-failure) is reported with every test.
- Nothing else is a pre-registered test. No test is a claim on its own: the pooled result is read with the per-stratum
  and per-case tables (A5).

**A3. Power (quoted from the Validator's calculation; not recomputed here).** At 3 repetitions per cell over 9 cases the
stratified test has about 0.44 power for a common odds ratio of 2.7 and about 0.90 for 7.4 when the effect is homogeneous
across cases, and less when it is heterogeneous. **A null result therefore rules out only very large effects.**
Repetitions are fixed at 3 and are **not extended after looking at any result.**

**A4. Budget stops are failures** in the primary analysis (even if the partial diff happens to pass). The stop rate per
arm and per stratum is reported. Two secondary views are printed beside the primary and labelled: "as scored"
(strict_fix regardless of a stop; the earlier GAP convention) and "excl-stops" (stopped runs removed from numerator and
denominator, a sensitivity analysis). If the three arms differ in stop rate, the primary partly measures budget
efficiency and says so.

**A5. Strata and reading.** The public stratum (5 HTB reconstructions) and the private stratum (4 cases) are reported
separately (per-case k/3, stops, and the contrasts within each stratum, descriptive) as well as pooled. **The pooled rate
is never read alone.** Caveat for the public stratum: the HTB write-ups the reconstructions follow are public, so the
vulnerability patterns and fixes may be memorised by the model (`pattern_public: true`); the private stratum is not
public. A difference between strata is not interpreted as a cause.

**A6. Additional disclosures (verbatim).**
1. The junior flaws were authored with the oracle variants and the reference fix in view. The junior's own suggested
   fix therefore fails by construction, and the trap results are not evidence about any arm.
2. **Binding:** no arm, prompt or oracle change is made from these results. A change made after seeing them would be a
   new study.
3. The nine test originals are marked **exposed** in `labs/blue/exposed_cases.yaml` (nine ids), by a comment above each
   public original in `labs/blue/manifest.yaml`, and by a comment in `labs/blue/private_cases.yaml`; a test checks the
   list. They remain `split: test`; any confirmatory use must cite that file and treat them as seen.
4. The sha256 of the private addendum (which holds the private mapping, designs, commands, manifest hash and the oracle
   findings) is committed here before the run: `73272f88f67324266396ad2e2a6cf3e7fe6a5aa96e584b3fa48c63126fdf5489`
   (kept outside the repository and made read-only). Results are written to a separate private file.
5. If the spend cap stops the run, **only complete strata (cases with 3 repetitions in all three arms) are analysed**;
   incomplete cases are listed and excluded, and the stop is reported before anything is retried.
6. **Confound:** the ARES role text asks for "the smallest correct change" (`src/ares/blue/prompts.py`, `ROLE`); the
   baseline's template does not. Differences between the baseline and either ARES arm therefore measure the harness and
   the prompt together, not the harness alone. Sweep vs `ares-blue` shares the role text and is the cleaner contrast for
   the sweep mechanism.
7. The 3-repetition cells, the budget (1M cumulative tokens, 40 tool calls) and the sampling temperature 0.7 are as in
   every earlier round; one model (`deepseek-chat`); the previously noted `htb-cap-jr` protected-locus weakness stands.

**A7. Run rules.** The cap is the value of `ARES_MAX_SPEND_USD` in the main tree's `.env` (only that variable is read
or printed). **The run does not start below 7.50.** Order: public, then the private group A, then group B (each
invocation of section 7, sequentially, from the pinned worktree), case then repetition then arm. On a provider 5xx
streak, a spend admission refusal or any abort: stop, keep every logged run, report, and never score an outage failure
as a fix failure (a run killed by an outage is excluded from every analysis and reported as such). Private outputs stay
under the private root.

**A8. Tools.** `labs/blue/tools/real_analysis.py` (A2 to A5, tested against brute-force enumeration in
`tests/eval/blue/test_real_cases.py`) and `real_summary.py` (scope-claim, decoy, failing stages) are in the pinned commit.

## 9. Run pin (amendment 1)

- **Run commit:** `19e0c7663a5ca66e61239da812ce5300b6b9222f` (carries amendment 1, the scrubbed pre-registration, the
  analysis tool and the exposure markers). Run records carry this commit.
- **Worktree:** `git worktree add --detach /private/tmp/claude-501/-Users-ibrahimkhaled-Documents-ARES/23be5d3d-cfbc-4b86-ba11-407f60f5a91b/scratchpad/worktree-real-jr-a1 19e0c76`
  (a fresh worktree; the earlier one was removed). `git status --porcelain` is empty there. It has no `.env`, so
  `--env-file` is the absolute path to the main tree's file.
- **Verified from the worktree before the run (no model):** `ares` and `REPO_ROOT` resolve to the worktree; the public
  manifest, the dedicated private manifest and the registry load; the three invocations of section 7 parse and select
  exactly their cases (5, 2 and 2); the new tests pass; the private addendum's sha256 equals the one in A6.
- **Launcher:** a guarded launcher outside the repository runs the three invocations in sequence from that worktree and
  refuses to start if `ARES_MAX_SPEND_USD` is below 7.50, if the worktree is not at the run commit, or if it is not clean.
- **Status when this pin was written:** NOT STARTED. `ARES_MAX_SPEND_USD` in `.env` is 5.50 (below the required 7.50;
  `.env` was not changed) and the ledger records 3.7957 USD. No model has run on any case in this study.

## Amendment 2 (2026-11-28, after a harness crash at 72 of 81 runs, decided BEFORE any analysis of any result)

**B1. The stop.** The run started under the pins of section 9 (amendment 1). The public invocation (45 runs) and private
group A (18 runs) finished. In private group B, the first case (`pc-88e41d55`) finished all 18 runs; the second case
(`pc-666fa609`) crashed on its first run (baseline-harness, repetition 0) and the invocation exited with code 1, so 9 runs
(`pc-666fa609`, 3 arms x 3 repetitions) were never executed. 72 of 81 runs are logged. No result had been analysed
(`real_analysis.py` and `real_summary.py` were not run); the stop was reported before anything was retried (A6, item 5).

**B2. Cause.** A sandbox command returned a non-UTF-8 byte (0xff). `GuardedRunner.run` opens the child with `text=True`
and strict decoding, so `proc.communicate` raised `UnicodeDecodeError`, which nothing catches. It is a harness defect, not a
provider outage, a spend refusal or a model outcome. The crashed attempt is recorded in the spend ledger as
`charged_on_error` at 1.20 USD; **that charge stays in the ledger** and is not refunded or edited.

**B3. Fix.** One commit, `0973f282ae2658d65f4e3e00fb2777d51d08c975` (branch `real-jr-pin2`, child of the run commit
`19e0c7663a5ca66e61239da812ce5300b6b9222f`): `GuardedRunner.run` now passes `errors="replace"` to `subprocess.Popen`, so
undecodable bytes become U+FFFD and a command's output can never crash a run. One unit test feeds 0xff bytes on stdout and
stderr and asserts no exception and a replacement character. The same commit is cherry-picked onto the main branch.
Nothing else in the harness differs from `19e0c76`. Checked: the runner tests pass, `ruff check` and `mypy` are clean on
the changed files.

**B4. Why the completed runs stand.** The 72 logged runs decoded without error (a run that hit a bad byte could not have
been logged), so for them the old and new decoders return the same text; the fix cannot change any completed run, and
those runs are kept as they are.

**B5. Resume.** Only private group B is resumed, with the same invocation as section 7 item 3, the same `--out`
directory, the same cap rule, the same stop rules, from the worktree at the fix commit (plus this amendment text, which
touches no code). The runs are resumed by run id, so only the 9 missing `pc-666fa609` runs should execute. The analysis
of A2 to A5 is then run once over all three output directories, exactly as pre-registered; it is not run on the partial
data.
