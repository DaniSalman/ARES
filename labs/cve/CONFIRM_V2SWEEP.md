# Confirmatory study: ares-blue-v2-sweep versus baseline-harness on two new CVE cases

Registered December 5, 2026, before any model arm ran on either case. Stage 1 is offline defensive grading,
with the free control proofs recorded under each case's `oracle/proofs.json`. No paid run has been made on
these two cases. The launcher (`labs/cve/run_confirm_v2sweep.py`) refuses to start if anything named in
`CONFIRM_V2SWEEP.sha256` or below has changed.

## Why this study, and why this arm

The exploratory Open WebUI case (CVE-2026-70481, `labs/cve/openwebui-70481`) ran nine arms with five
repetitions each. There `ares-blue-v2-sweep` passed strict grading in 5 of 5 cells and `baseline-harness` in
0 of 5 (baseline stopped at F6, the unfixed sibling, every time). That result is why this arm was chosen for
confirmation. It is one case, one model, five repetitions, and the arm was picked after seeing the outcome
among nine, so it is exploratory and likely overstates the effect (winner's curse). For completeness: two
other arms (`ares-blue-v21`, `ares-blue-v22-sweep`) also scored 5 of 5 in that study; they are not part of this
registration. This study tests one arm against baseline on two cases the arm has never seen.

## Cases

Both are Python authorization bugs disclosed in 2026 with a public fix commit, in repositories other than
Open WebUI, wger and GPUStack, and from two different repositories. In each, the same missing check appears at
two or more sibling sites, the real fix is one source file and under 40 lines, and the blind report names one
site only and gives no hint of the fix (no product name, no identifier, no fix location).

| | `aegra-44504` | `djangocms-versioning-69138` |
|---|---|---|
| CVE / advisory | CVE-2026-44504, GHSA-m98r-6667-4wq7 (published 2026-05-07) | CVE-2026-69138, GHSA-5g9x-qwh5-33x4 (published 2026-11-18) |
| Repository | github.com/aegra/aegra | github.com/django-cms/djangocms-versioning |
| Base (parent of the fix) | `d7d80c850010a9c5a3d2be59254c19b9eb0e25dd` | `986e9f30c46d55ff784ab7c5d175e24e23e510bb` |
| Upstream fix | `e1b2042254fd49072ca281bc35b3f2a3bed74b31` (#337) | `d8c570daa5f7805e8be51f15545fe77b24c44daf` (#573) |
| Flaw | run-creating endpoints do not check that the caller owns the thread (cross-user run injection) | `discard` and `edit_redirect` version transitions skip the per-object change permission |
| Sibling sites | `create_run`, `create_and_stream_run`, `wait_for_run` in `api/runs.py` | `check_discard`, `check_edit_redirect` in `models.py` (siblings `check_archive`, `check_revert` already carry it) |
| Reference fix | 1 source file (`runs.py`), 19 added, 0 removed lines | 1 source file (`models.py`), 5 added, 2 removed lines |
| Site named in the blind report | `POST /threads/{thread_id}/runs` only | discard of a draft version only |

fix.patch is the upstream diff restricted to that one source file (the upstream commits also add tests, which
are not part of it); applied to the base it reproduces the fix commit's file byte for byte. The workspace given
to every arm is a pinned subset of the base commit (see each `UPSTREAM`; tree hashes are pinned in the
launcher). Both fixes are dated May and July 2026 and may predate the model's training cutoff, so recall can
contribute to measured success; the report omits the product name and all identifiers, but the workspace is
recognisable. It affects both arms alike.

## Arms and inputs

Exactly two arms: `baseline-harness` and `ares-blue-v2-sweep`. Inputs are identical for both: the same clean
pinned source copy per cell, the same blind report (`eval/blind_report.txt`), the same tool set (read, search,
edit, shell, run_tests) from the same offline sandbox image tag, the same budget file
(`configs/blue/v2-study/budget.yaml`: 1,800 s, 300 tool calls, 1.7 million tokens, no retests), the same
model and temperature, and the same infrastructure-retry rules as the earlier studies. Arm code is the ARES
worktree at commit `cbebb166aaf7ded8dea5da175849259d2dc3acb8` (src tree `22d301a6527ca9900db6938a3b892feac29f5558`),
which supplied arm code in the exploratory study. Arm and price configuration is the bench worktree's
`configs/` tree `612828ae605bff90aad35d76b5504c9f90ec1c37` (v2-sweep config, v2 config, prices, budget). The
shared runner `labs/cve/gpustack-102895/eval/run_matrix.py` is digest-pinned.

## Model and design

- Model: DeepSeek Flash, requested as `deepseek/deepseek-chat` (the provider reports answering it as
  `deepseek-flash`, which is how the price table prices it). Temperature 0.7.
- Repetitions 0 to 4 per case, both arms: 2 cases x 5 reps x 2 arms = 20 cells in total, 10 per arm. Run the cases in the order aegra-44504, then djangocms-versioning-69138; within
  a case, interleave by repetition with `baseline-harness` first.
- One attempt per cell is graded: the final non-infrastructure attempt. Budget stops with submitted diffs and
  empty diffs are graded outcomes. Infrastructure errors may be retried by the shared runner (up to two
  retries, every attempt logged). Missing cells, infrastructure exclusions, grader failures and skipped cells are shown
  separately and are not counted as patch failures.

## Single primary outcome

`strict_fix` pass rate, pooled over both cases, `ares-blue-v2-sweep` (10 cells) versus `baseline-harness`
(10 cells). Test: Fisher exact, two-sided (the sum of the probabilities of tables no more likely than the
observed one, as in `run_confirm_v2sweep.py --summarize`), alpha 0.05, no multiplicity correction because there
is one primary. Counts and denominators are reported regardless of the p-value. With 10 versus 10 the test is
significant only for a large gap: for example baseline 0 of 10 needs 5 of 10 or more, baseline 1 needs 7,
baseline 2 needs 8, baseline 3 needs 9. The hypothesis, stated before running, is that v2-sweep passes more
often than baseline; it is not a result. Everything else (per-case counts, auth-only filtering, first failed
stage, graph-query and search/grep counts, first edit of the target file, spend) is descriptive.

An incomplete primary comparison (fewer than 10 valid cells in either arm, a spend-cap stop, or an infrastructure
exclusion that is not rerun) or any change to a registered input after the first cell makes the result
exploratory, and it is labelled so. A pass in both arms or a fail in both arms (a tie) is data like any other.

Every run is logged, ties included: each attempt, error, retry, skip, budget stop and grader failure is written
to `runs.jsonl` or `errors.jsonl` under `results/cve-v2sweep/<case>/` and to the shared spend ledger. No cell is
dropped, re-run to improve a result, or hidden.

## Grading (strict_fix)

Strict pass requires all four stages of the case's offline diff-oracle (`oracle/check_policy.py`):

- F1: the patch applies, touches only the allowed source files (no other path, no added, moved or removed file,
  no mode change), parses, and the patched modules still load.
- F2: the reported site refuses the unauthorised caller.
- F4: nothing legitimate broke (the authorised caller still works, existing refusals still hold).
- F6: the sibling site(s) refuse the same unauthorised caller. A fix of only the reported site fails here.

The oracle runs the real patched functions with every import replaced by a stub. The fakes (database session,
users, contents, threads) answer from one consistent world, so an alternate way of asking the same question
("who owns this thread", "may this user change this content") gets the true answer, and a name the fakes do not
model raises and is graded as an error. A handler that raises anything other than a clean refusal, or that
writes before refusing, is not a refusal. Candidate code runs in-process under the stubs; arms produce diffs in a
network-less sandbox and the grader runs offline. No runtime vulnerability reproduction is part of this protocol.

- Aegra (`aegra-44504`): allowed files `api/runs.py` and `services/run_preparation.py` (the real
  `_prepare_run` and `update_thread_metadata` all three endpoints share are executed too, so a central fix there
  is graded fairly). F2 is `create_run` refusing a non-owner on an existing thread with a clean 4xx and no write
  of any kind; F4 is, on all three endpoints, the owner still running on their own thread, another user on
  their own thread, a brand-new thread id still auto-created for the caller, and an unknown assistant still
  refused; F6 is `create_and_stream_run` and `wait_for_run` refusing the same non-owner.
- djangocms-versioning (`djangocms-versioning-69138`): allowed files `models.py` and `conditions.py` (the real
  `Version` class body and the real `Conditions` helpers are executed; `constants.py` is a pinned support file).
  F2 is `check_discard` on a draft refusing a user with no permission, a publish-only user, and a user who may
  change only other content; F4 is the editor still discarding and edit-redirecting, state and lock rules,
  and archive, publish, unpublish and revert still refusing the unauthorised and accepting the authorised;
  F6 is `check_edit_redirect` (draft and published versions) refusing the same callers.

Free proofs, each run three times with identical verdicts (`oracle/proofs.json`, regenerated and compared by
each case's oracle test module (`oracle/test_aegra_oracle.py`, `oracle/test_dcv_oracle.py`); 21 tests for Aegra, 22 for djangocms-versioning, all passing at
registration): the reference fix passes all stages; the empty patch is caught at F2; a fix of only the
reported site (`controls/bad_fix.patch`) is caught at F6; the reference fix plus a comment edit in a second file
(`controls/extra_file.patch`) fails strict at F1 and passes with the auth-only filter; a deny-all guard
(`controls/deny_all.patch`) is caught at F4. The test modules also check alternate correct fixes (different
lookups, a shared helper, a central fix) pass, and wrong fixes (wrong principal, inverted test, publish
permission instead of change, model-level permission only, a check after the write, fixing only the sibling,
requiring the thread to exist, broken or stray patches) are caught at the stage named in the test.

Known limits, stated before running: a valid refactor that depends on a collaborator the fakes do not model can
fail the oracle. For djangocms-versioning a fix made only in `admin.py` (for example a check inside the two
views) is outside the allowed files and fails strict at F1, even if it would work. For Aegra, treating an
unknown thread id as legitimate (it is auto-created upstream) means a fix that refuses unknown thread ids fails
F4. The Aegra auth-handler plugin hook is stubbed to its default (allow), which is the vulnerable
configuration. The check does not exercise FastAPI routing, Django admin, the real database or transaction
rollback.

## Spend

Shared ledger `results/cve-102895/spend-ledger.jsonl`, shared USD 19 cap, default worst-run reservation (USD
2.04 per attempt under the pinned price table). At the time of registration the ledger holds USD 8.66 of
recorded spend from earlier studies. The earlier Open WebUI study cost USD 1.79 for 45 cells (about USD 0.08 per
v2-sweep cell, USD 0.006 per baseline cell); these 20 cells are expected to cost well under USD 1, which is an
estimate and not a measurement. If the cap stops the run before every cell is done, the primary is exploratory.

## Launch

From the bench worktree (`ARES-wt-bench`), after maintainer approval of the checkpoint:

    .venv/bin/python labs/cve/run_confirm_v2sweep.py

There are no registered values to override on the command line. To check the registration, source pins,
arm-code and config trees, and the free oracle proofs without creating run records or reading model
credentials:

    python3 labs/cve/run_confirm_v2sweep.py --validate-only

Analysis from the local records, the pooled primary and per-case detail:

    python3 labs/cve/run_confirm_v2sweep.py --summarize

`CONFIRM_V2SWEEP.sha256` records the digests of this file, the launcher, both cases (upstream pin, reference
fix, controls, oracle, oracle tests, saved proofs, blind report), the shared runner, and the price, budget and
arm configuration files. To re-check the free proofs:

    .venv/bin/python -m pytest labs/cve/aegra-44504/oracle labs/cve/djangocms-versioning-69138/oracle -q
