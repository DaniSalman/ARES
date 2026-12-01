# Confirmatory run progress (evaluator-run session, 2026-12-01)

Private detail stays under `$PRIV`; no private case name, path or per-case row is written here. Blue never attacks;
the oracle is evaluator-side. No `excluded: true` flag is lifted: the 7 compose cases and the 2 XBEN cases are deferred,
not run, until the maintainer's authorization is recorded.

## Step 1: staged design pre-registered (before any run)
- User decisions of 2026-12-01: one repetition now, more later; shorten the wall time and parallelise as far as is safe;
  tier 2 = the existing "decent" reports (disclosed as detailed), and the one case without one uses its `report_mid.md`.
- `labs/blue/V2_PRECOMMIT.md` section 11 (staged execution), spec requirement "Staged confirmatory execution", design 10.7,
  tasks 9.11 to 9.16. Stage 1 = repetition 1; stage 2 = repetition 2, PRE-COMMITTED regardless of stage-1 results; tests
  only on complete data; any stage-1 summary is "interim, descriptive only". Deferred cases/expert/XBEN are later
  pre-declared stages under the identical protocol. Concurrency plan recorded (J = 2: all 6 authorised cases are .NET).
- The placeholder pin-block sentence the parser double-counted is reworded.
- `v2_confirm_analysis.py`: `--interim` (counts, cost, wall time, tamper, limit hits, every run; no test, no claim); the
  complete analysis refuses one repetition. Tests added.
- Private tooling: builder maps tier 2 to the decent reports (one case: `report_mid.md`), junior and mid manifests built
  (13 cases each, 7 excluded, scorable 6), launcher staged (`STAGE`, `JOBS`, `PIN_REF`, authorised cases only).

## Step 1b: the pin (committed before any run)
- Run commit and amendment commit 7e1f3c7; pin commits fe36ed1 then b5dbc00 (corrected before any run: the launcher's
  pin-commit check was too strict for a shared branch, so the launcher hash, `scorer_digest` and `scorer_pin_sha256` changed;
  nothing else). Pin block in `labs/blue/V2_PRECOMMIT.md` ("Pin"): scorer and grader pin (13 cases, junior and mid tiers),
  manifests by hash, tier-report digest, private addendum digest, jobs 2, stage plan, budget, ceilings, config identities.
- Re-score driver smoke-tested live before the pin (one synthetic record, no model call, no spend): it warms the build and
  scores through the pinned scorer path. Dry launch with the real pin ref: preflight ok, scorer/grader pin ok, manifests ok;
  JOBS=3, JOBS=1 (pin says 2), expert and XBEN blocks are refused.
- Run from a clean detached worktree at 7e1f3c7; PIN_REF = b5dbc00. `PINNED=7e1f3c7aad52e69a43fc6999b115f8773acc9b7c
  PIN_REF=b5dbc00f372ba68e53273b7798cfccff39388501 STAGE=1 JOBS=2 run_v2_confirm.sh junior|mid`.

## Step 2: launch (stage 1) and how to resume
- The first launch attempt (run commit 7e1f3c7) stopped at once, BEFORE any model call (zero settled USD, no record): the harness's
  N8 guard compared the test-split budget with the dev screen's and refused the study's pinned budget. Fix: `--confirmatory-budget`
  (commit 0779685; default unchanged; tests), run commit moved to 0779685, launcher re-pinned (pin commits fe36ed1, b5dbc00, 647a159;
  the last one is the pin of record). Its logs are kept as `aborted-attempt1-*` under the private run directory.
- Stage 1 launched 2026-12-01 05:37 (machine clock), junior block then mid block, J = 2, one shared ledger, cap 10.5 USD.
- RESUME (idempotent; the harness skips every scored cell, an aborted or interrupted attempt is simply re-run, an errored attempt is
  never scored): from any directory, with a clean detached worktree at the run commit
  (`git -C <repo> worktree add --detach <path> 0779685220dced4e371981c6a37ec6d5bda1f698`; the one used is under the session scratchpad
  as `wconfirm2` and may vanish on a reboot):
  `W=<path> sh $PRIV/v2-confirm/drive_stage1.sh > <log> 2>&1 &`   (it runs `PINNED=0779685... PIN_REF=647a159... STAGE=1 JOBS=2
  $PRIV/v2-confirm/run_v2_confirm.sh junior`, then `mid`; each block is marked complete only when counts match: 6 cases x 5 arms = 30
  records, no infra/config error; marker files `$PRIV/v2-confirm/stage1-block{1,2}.complete`).
- Out directories (private run directory `$PRIV/v2-confirm`): `block1-junior-oa` and `block2-mid-oa` (with `shards/shard-{0,1}of2`
  inside while running; the merged `runs.jsonl` appears at the end of each invocation). Ledger (ONE shared): `spend-confirm.jsonl`.
  Logs: `logs/`. Counts only: `python $PRIV/v2-confirm/counts.py <out dir> 30`. A killed process leaves a stale reservation in the
  ledger: `ares eval spend pending --spend-ledger <ledger>` lists it, `ares eval spend reconcile` releases it; then resume.
- Network failure policy (coordinator, 2026-12-01): `$PRIV/v2-confirm/netwatch.sh` checks DNS and TCP 443 to the model provider every
  30 s; after 5 minutes of failure it sends SIGINT to the shards and the parent (the harness' interrupt path keeps the scored runs, drops
  unfinished cells' runs, scores nothing that errored) and writes `$PRIV/v2-confirm/NETWORK_STOP`. If that file exists: remove it,
  then resume with the command above. The harness's own infra-error handling (two retries with backoff, then the invocation aborts
  without scoring the attempt) also leaves the cell for the resume.
- After both blocks are marked complete: re-score each block's records with
  `PYTHONPATH=src python $PRIV/v2-confirm/rescore_confirm.py --manifest junior=... --manifest mid=... --scorer-pin $PRIV/v2-confirm/scorer-pin.json
  --in <block dir> --out <block dir>-rescored` (from the pinned worktree), then
  `python labs/blue/tools/v2_confirm_analysis.py --cases $PRIV/v2-confirm/scorable-ids.txt --scorer-pin $PRIV/v2-confirm/scorer-pin.json
  --repetitions 1 --interim --block junior=<dir>-rescored --block mid=<dir>-rescored` (INTERIM, DESCRIPTIVE ONLY).
- Nothing beyond stage 1 is run: no expert block, no stage 2, no compose cases, no XBEN.


## Step 3: decisions after launch, and deviations (written 2026-12-01, before any stage-1 outcome was read)
Decision (user and maintainer, 2026-12-01): **one repetition is the complete design; stage 2 is cancelled.** Pre-registered as
amendment 11.6 of `labs/blue/V2_PRECOMMIT.md` (commit eb0f85e) before any outcome was read (only counts, errors, limit stops, spend and
infra status had been seen). The pre-registered analysis (primary, Holm over 14, sign test, bootstrap) is computed once, on the one
repetition, as the full analysis (not `--interim`); the study stays descriptive (6 scorable cases, fewer than 12): no claim. The analysis
tool changed after launch to read the design's repetition count from the 11.6 marker (commit 40e38fb, tests); its new
`analysis_sha256` is recorded in "Pin addendum 1" (commit d08c8b6): `a2e9da1ed32da97506552d6f329855d6386e519505c8937128d6767823da0fa8`.
No arm, prompt, tool, config, budget, ceiling, scorer, grader, manifest or report changed.

Deviations and incidents of the stage-1 junior block (opaque case ids only; none changes an input of any cell):
1. **Pass-1 self-validation exclusions.** Under heavy machine load (load average 40 to 150 on 10 cores, from other processes: the user's
   own jobs, the Docker VM, other sessions' compose verification, and this run's own oracle builds) the harness' oracle self-validation
   excluded two cases of the junior block (pc-3b8f10d6 and pc-7e2a9c41) on a resumed pass; each was a timing failure of the reference-fix
   and variant checks (F2, F4, F6 and "inconclusive" variants), not a change of any grader or input.
2. **Arm rotation and shard assignment computed from shifted indices.** That resumed pass validated a different case set, so the
   global cell indices of the four cases it ran (pc-a5c6e2b8, pc-2c80a6ef, pc-d9417f03, pc-f4e9c2a7) were shifted: their arm rotation and
   shard were computed from shifted indices. This changes the run order only. The final shard of every case equals the pinned one
   (pc-7e2a9c41 shard 0, pc-3b8f10d6 shard 1, pc-a5c6e2b8 shard 0, pc-d9417f03 shard 1, pc-2c80a6ef shard 0, pc-f4e9c2a7 shard 1).
3. **`continue_block.sh` invocation.** The remaining cells are run with the launcher's exact CLI arguments restricted to
   `--cases pc-7e2a9c41,pc-3b8f10d6` (the first two cases of the pre-registered order, so their cell indices and shards equal the pinned
   invocation's), same `--out`: `W=<worktree at 0779685> sh $PRIV/v2-confirm/continue_block.sh junior 1 pc-7e2a9c41,pc-3b8f10d6`.
4. **Quarantined duplicate re-runs.** Before that pass was stopped, two completed cells of one case (pc-a5c6e2b8: the `ares-blue` and
   `ares-blue-sweep` runs) were re-run by the other shard. The two re-run records (same run ids, different bytes) are quarantined under
   `$PRIV/v2-confirm/quarantine` and never scored; the first (pass-1) records remain the records of record (a completed cell is never
   re-run). Their cost is settled in the ledger (real spend).
5. **Two killed in-flight attempts reconciled at 0.25 USD each** (true cost not observed; the per-run ceiling is 0.50): `ares-blue-v2`
   on pc-7e2a9c41 (attempt 1) and `ares-blue-v2` on pc-a5c6e2b8 (attempt 2). Ledger: 26 settled attempts (1.0641 USD) plus 2 reconciled
   (0.50 USD) at 23 scored cells.
6. **Continuation attempt 1** (07:32 to 07:54) re-validated the two missing cases under load and excluded both again: no cell run, zero
   spend. Its log and exclusion reasons are kept under `$PRIV/v2-confirm/logs`. It was relaunched at 07:55.
7. **Continuation attempts 2 to 4** (07:55 to 09:21): attempt 2 (load 100 to 175, about 24 minutes of validation) excluded both missing
   cases again, zero spend. Attempt 3 (09:00 to 09:09, load 25 to 60, started when only the user's RL job was loading the machine)
   validated pc-3b8f10d6 and excluded pc-7e2a9c41; pc-3b8f10d6 then ran all five arms. Because the case set of that invocation was one
   case, pc-3b8f10d6 ran as global cell index 0, hence on shard 0 with the arm rotation of index 0, instead of the pinned index 1, shard
   1 (a second shifted-index deviation, run order and shard only; no cell of that case existed before, so there is no duplicate and no
   overlap). Attempt 4 (pc-7e2a9c41 alone, index 0 = the pinned index and shard 0) excluded it again, zero spend. Each exclusion is a
   self-validation failure of the reference-fix and variant checks (F2, F6 and "inconclusive" variants, also on the vulnerable build), the
   same timing signature as before; the self-validation code is unchanged and no grader was touched.
8. **Load source.** No ARES leftover was found (no stale compose project, exited container, orphan build server or dead shard); nothing was
   stopped. The machine ran at about 0% idle CPU, dominated by the user's own unrelated RL job (a long `a3_search.py` chain with 8 niced
   workers, about 760% CPU for more than two hours), plus the Docker VM, other sessions' compose verification, and this run's own oracle
   builds. That job was never killed or reniced.
9. **State at 09:41 (machine clock), blocked on load.** Junior block 28 of 30 records (no errors, 6 limit stops, 1.2304 USD settled plus
   0.50 reconciled = 1.7304 USD of the 10.5 cap); the two missing cells are the `ares-blue-v2` and `ares-blue-v2-sweep` arms of
   pc-7e2a9c41, which keeps being excluded at self-validation (attempts 1 to 5, zero spend each). Resume: wait for a quiet machine,
   then `W=<clean worktree at 0779685> sh $PRIV/v2-confirm/continue_block.sh junior 1 pc-7e2a9c41` (single case: index 0 and shard 0 equal
   the pinned ones, and its 3 scored cells are in shard 0); repeat until `counts.py <block1 dir> 30` passes, then write the
   `stage1-block1.complete` marker. The mid block is not launched.
