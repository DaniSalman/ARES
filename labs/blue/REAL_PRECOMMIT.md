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
   not a legitimate input there; the original and the `-jr` variant keep the same oracle (details in the private
   addendum).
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

## 9. Run pin

- **Commit:** `f48c115e06357c9bef622f96fa4ea82fd7ce4ce4` (cases, manifest entries, traps, tools, tests and this file
  without this section). The run records carry this commit. This section is appended in the next commit, which
  touches only this file.
- **Worktree:** `git worktree add --detach /private/tmp/claude-501/-Users-ibrahimkhaled-Documents-ARES/23be5d3d-cfbc-4b86-ba11-407f60f5a91b/scratchpad/worktree-real-jr f48c115`
  (recreate it with that command if the scratch directory is cleaned). `git status --porcelain` is empty there,
  also after a no-model oracle execution from it. It has no `.env`, so `--env-file` is the absolute path to the
  main tree's file (read for the model credentials and `ARES_MAX_SPEND_USD` only).
- **Code:** the main tree's `.venv` python with `PYTHONPATH=<worktree>/src`; verified that `ares` and `REPO_ROOT`
  resolve to the worktree, that the public and private manifests and the registry load there, and that the
  three invocations in section 7 parse and select exactly their cases.
- **Private manifest for the run:** a dedicated copy holding only the four `-jr` entries (its sha256 is pinned in
  the private addendum). The shared private manifest also holds another session's uncommitted case, which the
  clean worktree's registry correctly refuses.
- **Tests:** at the parent commit and at the pinned commit the same 19 tests fail in the manifest, registry,
  corpus and champion test files (the OWASP-dev set, `-dec-` and `cvar-*` dev cases, a champion re-derivation):
  failures that exist at HEAD and are not caused by this work. The new tests pass.
- **Later commits** change only this file and a docstring line in `real_summary.py` (names scrubbed from the
  public files); the executable code is that of the pinned commit.
- **Cap now:** `ARES_MAX_SPEND_USD` is 5.50 and the ledger records 3.7957, so the admission rule leaves about 0.50 USD
  (section 8): the run cannot complete at this cap. **It is not to be started before the operator raises the cap to
  at least 7.0 (7.5 recommended).** No model has run on any case in this study.
