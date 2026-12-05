# wger Blue remediation: DeepSeek V4-Pro addendum

Status: EXPLORATORY-PREREGISTERED. Written December 4, 2026, before any deepseek-v4-pro
arm run. It was written AFTER partial results of the deepseek-chat (Flash) study were visible
(repetitions 0-3 complete, repetition 4 in progress; 54 records including infrastructure retries). The choice to
run Pro, the arm subset and the 400k budget were made with that knowledge. All registration in
this file therefore labels results exploratory, even though every rule below is fixed before the
first Pro call.

## Registration

- Model: deepseek/deepseek-v4-pro (provider-reported response.model confirmed as
  deepseek-v4-pro in a ledger-free probe), temperature 0.7. A probe of two calls
  (one tool-call turn, one tool-result turn, about 1,000 tokens, under USD 0.002) confirmed that
  temperature 0.7 is accepted. It is not part of the study ledger.
- Arms, in this order within each repetition: baseline-harness, ares-blue-v22,
  ares-blue-sweep. Code for v22 comes from /Users/ibrahimkhaled/Documents/ARES-wt-v22 at cbebb16.
  Baseline and sweep come from the bench worktree at 9b2f41c with unchanged arm configs.
- Repetitions 0-4, interleaved: repetition 0 for all arms, then repetition 1 for all arms, and so
  on, up to 5 repetitions x 3 arms = 15 cells.
- Per-run budget, identical for every arm: 1,800 s, 300 tool calls, 400,000 cumulative tokens,
  no retests (eval/budget_v4pro.yaml). DEVIATION from the Flash study, which allowed 1,700,000
  tokens: stated here because the USD 7 cap cannot start enough runs at the Flash token ceiling
  and the conservative Pro price. A run that reaches 400,000 tokens ends as a budget stop and is
  graded on its submitted diff like any other (empty diffs count as failures). Because the
  token ceiling is lower than in the Flash study, Pro and Flash results are NOT directly comparable.
- Hard spend stop: USD 7.00 actual (ledger) spend for this study, on a dedicated ledger
  (results/cve-43976/spend-ledger-v4pro.jsonl, output directory results/cve-43976/study-deepseek-v4pro).
  Each attempt reserves its worst case: 400,000 tokens at the dearer rate, USD 1.584. The run that
  would take actual spend plus reservations above USD 7.00 is not started; no later cell is
  started either. Skipped cells are reported as missing, not as failures.
- Price pin (configs/prices.yaml, added entry only, no other entry changed): input USD 1.32/M,
  cache hit USD 1.32/M (no discount assumed), output USD 3.96/M. Source note: conservative upper
  bound; published rates conflict (Aug 2026 V4-Pro-0813 report). Real billing can only be lower,
  so ledger spend overstates real spend.
- Oracle: unchanged. Same case, source pin, blind report, fix.patch, controls and oracle files;
  hashes are those in PREREG.sha256 (check_policy.py a1070461..., proofs.json f1aaf778...,
  blind_report.txt fe180683..., source_sha256.json 8568d473...). Strict pass and auth-only
  mean exactly what PREREG.md defines.
- Primary comparison: strict pass of ares-blue-v22 versus baseline-harness, two-sided Fisher
  exact, with pass counts and denominators reported regardless of the p-value. The two
  arms may end with unequal denominators if the cap stops the study mid-repetition; the
  primary is computed on all valid cells per arm and the imbalance is stated. Secondary
  (descriptive, unadjusted): ares-blue-sweep versus baseline; auth-only counts; first failed
  stage; graph-query and search/grep call counts; first tool step editing the primary file.
- Infrastructure handling follows the shared runner: up to three attempts per cell on
  infrastructure errors, the final non-infrastructure attempt is graded, all attempts and errors
  are logged, grader failures and config errors are shown separately and not counted as patch
  failures.
- Launcher and analysis: eval/run_matrix_v4pro.py, eval/summarize_v4pro.py (reuse the Flash
  runner and summarizer unchanged; the Flash files are not edited). Hashes are pinned in
  PREREG_V4PRO.sha256, which the launcher verifies before any call.

## Launch

From ARES-wt-bench, after the Flash study has finished:

    .venv/bin/python labs/cve/wger-43976/eval/run_matrix_v4pro.py --model deepseek/deepseek-v4-pro \
      --arms baseline-harness ares-blue-v22 ares-blue-sweep --reps 0 1 2 3 4 --skip-on-error \
      --code-root ../ARES-wt-v22 --out results/cve-43976/study-deepseek-v4pro --cap 7 \
      --ledger results/cve-43976/spend-ledger-v4pro.jsonl

Summarize with `python labs/cve/wger-43976/eval/summarize_v4pro.py results/cve-43976/study-deepseek-v4pro`.

## Caveats carried from PREREG.md

The April 2026 wger fixes may predate training cutoffs, so code recall can contribute to
success. The unit of inference is repetitions on one case. Any change to a pinned file after an
outcome is seen makes the result exploratory (it already is).
