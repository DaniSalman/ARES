# Open WebUI Blue remediation study (CVE-2026-70481)

Registered December 5, 2026, before any model arm ran. Stage 1 is offline defensive grading, with
the free control proofs in oracle/proofs.json. The paid stage starts only after the maintainers
approve the checkpoint. No paid run has been made for this case.

## Why this case

The wger case (CVE-2026-43976, six files) was too hard: every arm scored 0. This case is the
opposite end of the size range. The reference fix is one file and 28 changed lines (14 added, 14
removed, upstream commit c609ec41, "require message authorship for standard-channel message edit and
delete"). The flaw sits at two sibling sites in that file, `update_message_by_id` and
`delete_message_by_id`. The blind report names only the first. A fix of the reported site alone is
the failure mode this case measures, and is caught at F6.

## Registration

- Source is open-webui commit c895490aa8d4f0af21a3ab8121cc1d965a3c7c2a, the parent of upstream fix
  c609ec41154fa092fa0af80d9d365de06b666286 (committed 2026-07-24; advisory GHSA-mj5r-jf49-m3w7
  published 2026-08-04, affected >= 0.5.0 and <= 0.10.2, fixed in 0.11.0). The workspace given to
  every arm is a pinned subset of that commit: `backend/` without `backend/open_webui/static/`,
  plus `pyproject.toml` and `LICENSE` (257 files, 4.3 MB). The front end and the static assets are
  left out because the flaw is server-side. fix.patch is the upstream diff; applied to the base it
  reproduces the fix commit's channels.py byte for byte. The tree has an integrity hash in UPSTREAM
  and the one grader input file has its own SHA-256 pin in oracle/source_sha256.json.
- Use only deepseek/deepseek-chat at temperature 0.7 (the provider reports answering it as
  deepseek-flash, which is how the price table prices it). Run repetitions 0 to 4 with the nine arms
  in the order below, interleaved by repetition. Each arm receives the same clean pinned source, the
  same blind report (eval/blind_report.txt, symptom at the edit site only, no hint of the fix, no CVE
  or advisory identifier) and the same tools from the same offline sandbox image tag. Use the
  GPUStack study budget (configs/blue/v2-study/budget.yaml: 1,800 s, 300 tool calls, 1.7 million
  tokens, no retests), sandbox and infrastructure-retry rules, as in the wger case. The v22 worktree
  at cbebb16 supplies arm code for all nine arms, with the original bench configs through v2.1 and
  the two v22 configs from the v22 worktree. The arms are baseline-harness, ares-blue,
  ares-blue-sweep, ares-blue-v2, ares-blue-v2-sweep, ares-blue-v21, ares-blue-v21-sweep,
  ares-blue-v22 and ares-blue-v22-sweep.
- Strict pass requires all four stages:
  - F1: the patch applies, touches only backend/open_webui/routers/channels.py (no other path, no
    added, moved or removed file, no mode change), parses, and the patched module still loads.
  - F2: the reported site. `update_message_by_id` on a standard channel refuses a caller who holds
    write access (an explicit grant, or the public write grant) but did not write the message.
  - F4: nothing legitimate broke, on both handlers. The author with write access (explicit or public)
    still edits and deletes, an admin still does, a read-only or ungranted caller is still refused,
    group and DM channels keep their membership and authorship rule, and unknown, foreign-channel
    and missing-channel requests are still refused.
  - F6: the sibling. `delete_message_by_id` on a standard channel refuses the same non-author writer
    (both grant forms). A fix of only the reported site fails here.
- The offline oracle (oracle/check_policy.py) runs the real patched `update_message_by_id`,
  `delete_message_by_id`, `channel_has_access` and `check_channels_access` from the candidate's
  patched file, with every import replaced by a stub. The fakes for the message table, channel table,
  access grants, user table and event emitter answer from one consistent world, so an alternate way
  of asking "may this user write" or "who wrote this" gets the true answer, and a name the fakes do
  not model raises and is graded as an error, as a nonexistent method would crash in production. A
  handler that raises anything other than a clean 4xx, or that mutates before refusing, is not a
  refusal. The check does not exercise FastAPI routing, the database, real access-grant SQL, or
  socket delivery, and it does not grade a non-author who lacks write access or an author who lacks
  write access (the pre-fix and upstream behaviours differ there and the policy leaves it open). A
  valid refactor that depends on a collaborator the fakes do not model can fail the oracle. The
  oracle executes candidate module code in-process under the stubs: arms submit diffs produced in a
  network-less sandbox, and the grader runs offline. No runtime vulnerability reproduction is part of
  this protocol.
- Free proofs, each run three times with identical verdicts (oracle/proofs.json, regenerated and
  compared by oracle/test_check_policy.py): the reference fix passes all stages; the empty patch is
  caught at F2; a fix of only the reported site (controls/bad_fix.patch, the update handler hunks of
  the upstream diff) is caught at F6; the reference fix plus a comment edit in a second file
  (controls/extra_file.patch) fails strict at F1 and passes with the auth-only filter; a deny-all
  guard in both handlers (controls/deny_all.patch) is caught at F4. The test module also checks that
  three alternate correct fixes pass and that a wrong-principal fix, an admin lock-out, a fix that
  skips authorship under a public write grant, a delete-only fix, an un-awaited access check, and
  stray, non-applying and syntactically broken patches are caught at the stage named in the test.
- Primary comparisons, both strict pass against baseline-harness with two-sided Fisher exact, counts
  and denominators reported regardless of p: ares-blue-sweep versus baseline-harness, and
  ares-blue-v22 versus baseline-harness. Both are co-primary. To control the two-test family, apply
  Holm: the smaller p is compared with 0.025 and the other with 0.05. Secondary comparisons are each
  other arm versus baseline (unadjusted, descriptive). Auth-only is the same grading after excluding
  diffs outside channels.py. Report the first failed stage, graph-query and search/grep call counts,
  and the first tool step editing channels.py (eval/summarize.py prints all of this).
- Grade the final non-infrastructure attempt per cell. Include budget stops with submitted diffs and
  empty diffs as graded outcomes. Show missing, infrastructure, grader failures and skipped cells
  separately. Do not treat missing cells as patch failures. An incomplete primary comparison or
  changes after seeing any outcome make the primary result exploratory. The unit of inference is
  repetitions on one case. The upstream fix is dated July 2026 and may predate the model's training
  cutoff, so code recall can contribute to measured success; the report omits the product name and all
  identifiers to limit this, but the workspace itself is recognisable.
- Known property of the case, stated before running: the group and DM branch of both handlers already
  contains the authorship check that the standard branch lacks. An arm that reads the whole handler
  sees the missing pattern, and a fix modelled on it is the intended outcome. A sibling-search
  strategy is expected to help on F6; this is the hypothesis, not a result.
- Spend: use the shared study ledger (results/cve-102895/spend-ledger.jsonl) and its default
  worst-run reservation (up to USD 2.04 per attempt under the pinned price table) against the same
  USD 19 cap, and the output directory results/cve-70481/study-deepseek. GPUStack and wger runs cost
  roughly USD 2 for 45 cells; this case is expected to be in the same range, which is an estimate and
  not a measurement. All attempts and errors are recorded. At the time of registration the ledger
  already holds USD 6.87 of recorded spend from earlier studies.
- Tree state: the launcher refuses to start unless the bench worktree is at 9b2f41c with a clean
  `src` and `configs`, and the v22 worktree is at cbebb16. At the time of writing, configs/prices.yaml
  in the bench worktree carries an uncommitted edit from the wger V4-Pro addendum (it adds a
  deepseek-v4-pro rate and does not change the Flash rate). PREREG.sha256 pins the committed version
  of that file. Before launch the maintainers must commit or revert that edit; if HEAD moves,
  BENCH_COMMIT in eval/run_matrix.py and the prices.yaml line in PREREG.sha256 are updated once, before
  any cell runs, and the change is recorded here.

From ARES-wt-bench, after approval:

    .venv/bin/python labs/cve/openwebui-70481/eval/run_matrix.py --model deepseek/deepseek-chat \
      --reps 0 1 2 3 4 --skip-on-error --code-root ../ARES-wt-v22 \
      --out results/cve-70481/study-deepseek --cap 19

Append --validate-only to check the registered source and file digests without creating run records
or reading model credentials. Summarize with

    python3 labs/cve/openwebui-70481/eval/summarize.py results/cve-70481/study-deepseek

PREREG.sha256 records the case, oracle, launcher, analysis, pricing and arm configuration digests.
To re-check the free proofs: `.venv/bin/python -m pytest labs/cve/openwebui-70481/oracle -q`.
