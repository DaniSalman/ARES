# wger Blue remediation study

Registered December 4, 2026, before any model arm ran. Stage 1 is offline defensive
grading. The paid stage starts after the maintainer approves the checkpoint.

- Source is wger commit 0091ab43d8e29f13581e4419747cfe40fc58c01c. The reference
  patch contains the six production authorization files from e1d329ff and b51f472.
  The full local archive and the grader's six input files have separate SHA-256 pins.
- Use only deepseek/deepseek-chat at temperature 0.7. Run repetitions 0–4 with
  nine arms in the order below. Each arm receives the same clean pinned source,
  blind report and tools from the same offline sandbox image tag. Use the
  GPUStack matrix defaults for the arm budget (1,800 s, 300 tool calls,
  1.7 million tokens, no retests), sandbox and retries. The v22 worktree at cbebb16
  supplies arm code for all nine arms, with the original bench configs through
  v2.1 and the two v22 configs from the v22 worktree.
- Strict pass requires F1 (valid patch confined to six authorization files),
  F2 (the main authorization guard denies disallowed synthetic identities),
  F4 (legitimate authorization and existing role exceptions are preserved), and
  F6 (all 16 sibling guard checks agree with the intended policy).
- The offline oracle interprets the actual patched Python guard syntax against a
  synthetic authorization truth table. It checks that surrounding control flow
  is preserved. Its accepted language covers inline predicates and one shared
  helper. Valid refactors outside this language can fail the oracle. The checks
  do not exercise Django dispatch, database lookups, or templates, and F4 measures
  authorization behavior only. No runtime vulnerability reproduction is part
  of this protocol. The controls and their three repetitions are in
  oracle/proofs.json.
- Primary comparison is strict pass for ares-blue-v22 versus baseline-harness
  using two-sided Fisher exact, with pass counts and denominators reported
  regardless of p. Secondary comparisons are each other arm versus baseline
  (unadjusted, descriptive). Auth-only is the same grading after excluding
  diffs outside the six files. Report the first failed stage, graph-query and
  search/grep call counts, and the first tool step editing the primary file.
- Grade the final non-infrastructure attempt per cell. Include budget stops
  with submitted diffs and empty diffs as graded outcomes. Show missing,
  infrastructure, grader failures and skipped cells separately. Do not treat
  missing cells as patch failures. An incomplete primary comparison or changes
  after seeing any outcome make the primary result exploratory. The unit of
  inference is repetitions on one case. The April 2026 fixes may predate model
  training cutoffs, so code recall can contribute to measured success.
- Use the shared GPUStack study ledger and its default worst-run reservation
  against the same USD 19 cap. Similar GPUStack run costs give a rough USD 1.97
  estimate for 45 cells, excluding retries. The default reserve is up to USD
  2.04 per attempt under the pinned price table. All attempts and errors are
  recorded. The table reads actual spend and outstanding reservations from the
  shared ledger.

From ARES-wt-bench, after approval:

    .venv/bin/python labs/cve/wger-43976/eval/run_matrix.py --model deepseek/deepseek-chat \
      --reps 0 1 2 3 4 --skip-on-error --code-root ../ARES-wt-v22 \
      --out results/cve-43976/study-deepseek --cap 19

Append --validate-only to check the registered source and file digests without
creating run records or reading model credentials. The nine default arms are
baseline-harness, ares-blue, ares-blue-sweep, ares-blue-v2, ares-blue-v2-sweep,
ares-blue-v21, ares-blue-v21-sweep, ares-blue-v22, and ares-blue-v22-sweep.
PREREG.sha256 records the case, oracle, launcher, analysis, budget, pricing and
arm configuration digests.
