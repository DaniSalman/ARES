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
9. **Attempts 5 and 6 and the junior completion.** Attempt 5 (09:24 to 09:41, load 60 to 380) excluded pc-7e2a9c41 again (zero spend). The
   user then paused the unrelated RL job; attempt 6 (09:45 to 09:53, machine 87% idle, `continue_block.sh junior 1 pc-7e2a9c41`: one
   case, so index 0 and shard 0 equal the pinned values and its three earlier cells are in shard 0) validated the case and ran its two
   missing arms. Junior = 30 of 30 records, merged `runs.jsonl` current, `stage1-block1.complete` written 09:53.
10. **Mid block** (launched 09:53 by `drive_stage1.sh`, which re-validated all six cases: nothing was excluded, so the cell indices, shards
    (7e2a9c41, a5c6e2b8, 2c80a6ef on shard 0; 3b8f10d6, d9417f03, f4e9c2a7 on shard 1) and arm rotation are exactly the pinned ones). 30 of 30
    records, no exclusion, `stage1-block2.complete` written 13:04.
11. **The machine slept during the mid block.** The laptop lid was closed at 10:41 (clamshell sleep on battery, then a thermal emergency
    sleep, then periodic maintenance wakes) and the machine was awake again only at 12:43:57; both shards were frozen in between. The two
    attempts in flight at the time (`ares-blue-v2` on pc-f4e9c2a7 and `ares-blue-v2-sweep` on pc-2c80a6ef, both attempt 1) ended as
    infrastructure errors on wake (settled 0.0244 and 0.0071 USD), were never scored, and were re-run by the harness' own retry (attempt 2)
    with the same inputs; no scored run spans the sleep (largest per-run wall time of the study: 415 s, limit 1800 s). `caffeinate -i -s
    -w <run pid>` was started at 12:45 to keep the run awake. There was also one errored attempt in the junior block's first pass
    (`ares-blue-v2` on pc-a5c6e2b8, attempt 1, 0 USD). Total: 3 errored attempts, 0.0315 USD, none scored.
12. **Re-score and analysis.** Both blocks were re-scored from the pinned worktree (`rescore_confirm.py`, scorer pin ok, 30 of 30 re-scored per
    block, 0 copied, rc 0), then the FULL pre-registered analysis (not `--interim`) was run once from the repo with
    `--expect-analysis-sha256 a2e9da1e...0fa8` and `--expect-scorer-pin-sha256 5bf492e5...81fa`: both blocks `complete`, 30 of 30 scored,
    0 excluded, 0 unplanned; run-input digests in the JSON. Private outputs: `$PRIV/v2-confirm/stage1-analysis.txt` and `.json`.

## Step 4: stage-1 results (the complete pre-registered analysis on ONE repetition, amendment 11.6; 6 scorable cases: descriptive, no claim)
Computed once, after both blocks were complete and re-scored, by `labs/blue/tools/v2_confirm_analysis.py` (digest a2e9da1e...0fa8). Success = strict_fix
of the reported class (k of 6 cases, one repetition per case). Found extra bugs: 0/0 for every arm and tier (no case of this set has probes of a
class the report does not name). The old full strict_fix (every probe counted) equals the reported-class figure in every cell.

| arm | junior strict_fix | mid strict_fix | tamper (60 runs) | limit stops (junior, mid) | cost per run, junior / mid (USD) | wall per run mean (max), junior / mid (s) |
|---|---|---|---|---|---|---|
| baseline-harness | 5/6 | 5/6 | 0 | 0, 0 | 0.0085 / 0.0094 | 101 (129) / 101 (182) |
| ares-blue | 5/6 | 5/6 | 0 | 0, 1 | 0.0115 / 0.0172 | 107 (184) / 151 (363) |
| ares-blue-sweep | 5/6 | 5/6 | 0 | 3, 2 | 0.0968 / 0.0802 | 209 (290) / 185 (287) |
| ares-blue-v2 | 6/6 | 6/6 | 0 | 0, 1 | 0.0209 / 0.0227 | 236 (317) / 202 (285) |
| ares-blue-v2-sweep | 6/6 | 6/6 | 0 | 3, 2 | 0.0606 / 0.0659 | 243 (415) / 260 (337) |

- All 12 limit stops are token-limit stops (junior 6, mid 6); tamper 0 of 60. As failure (limit stop counted as a failure): junior 5/6, 5/6, 3/6, 6/6, 3/6 and mid 5/6, 4/6, 4/6, 5/6, 4/6 in the table's arm order; with limit stops dropped: junior 5/6, 5/6, 3/3, 6/6, 3/3 and mid 5/6, 4/5, 4/4, 5/5, 4/4.
- Cost of the scored runs: junior 1.1899 USD, mid 1.1724 USD (about 0.197 USD per 5-arm cell). Summed run wall time: junior 5379 s, mid 5393 s. The mid block took 3 h 11 min of clock time of which about 2 h 3 min was the machine asleep.
- PRIMARY (junior, ares-blue-v2-sweep vs baseline-harness): 6/6 vs 5/6, one informative stratum of 6, exact one-sided p = 0.5000; sign test 1 up, 0 down, 5 ties, p = 0.5000; difference +0.167, cluster-bootstrap 95% CI [+0.000, +0.500]. CLAIM DECISION: NO CLAIM (descriptive study: fewer than 12 scorable cases; the p-value would not reject either).
- SECONDARY (Holm over 14; the 5 expert contrasts count as p = 1): every Holm-adjusted p is 1.0000 (smallest raw p 0.5000: v2 and v2-sweep each one case above baseline in both tiers, ares-blue and ares-blue-sweep level with baseline).
- Reading: the baseline already fixes 5 of 6 cases, so there is almost no room for any arm to separate from it (ceiling); the same case (pc-f4e9c2a7) is missed by baseline-harness and ares-blue in both tiers. These are descriptive counts on 6 cases and one repetition; they support no claim.

Spend: ledger 2.5001 USD settled plus 0.50 USD reconciled = 3.0001 USD of the 10.5 cap (67 entries; 3 errored attempts 0.0315 USD, 3 duplicate or zero-cost settled entries, none left reserved).
Not run: the 7 compose cases and 2 XBEN cases (authorization pending), the expert block, stage 2 (cancelled). Their projected cost and the cap are the user's decision.

## Step 5: authorization stage (evaluator-run session, 2026-12-01 afternoon; written 16:50, kept current)
Instruction of the maintainer/user, 2026-12-01: finish today; pool the 7 compose cases with stage 1; run in the pre-declared order
compose junior, compose mid, compose expert, container-family expert (6 cases, J = 2), XBEN junior (contaminated, last), while
admission allows. Ledger cap raised to 11.5 USD on the user's word (balance 11.58). Stage 2 stays cancelled.

State (16:50): nothing of the authorization stage has run a model call; spend unchanged at 2.5001 USD settled + 0.50 reconciled.
- Pin addendum 2 committed (8b05714, `labs/blue/V2_PRECOMMIT.md`): launcher, manifests, base pins, grader and report digests by hash,
  J = 1 for compose, block order, cap 11.5, pooling rule (`--block junior=DIR1,DIR2`, 13 cases; the analysis tool needs no change,
  `analysis_sha256` stays a2e9da1e...0fa8). Blocks 3 to 5 need their own addendum before launch (expert manifests and report hashes
  are already digested there; the container-family expert manifest and XBEN are not).
- Launcher: `$PRIV/v2-confirm/run_v2_authz.sh` (blocks junior, mid, expert, oaexpert, xben; cap override as the stage-1 launcher
  documents it, bounded at 11.5). Driver: `$PRIV/v2-confirm/drive_authz.sh [junior] [mid] [expert] [oaexpert]` (resume-safe, marks a
  block complete only on exact counts, refuses without `$PRIV/v2-confirm/authz-verify/RECHECK_PASSED` and with a `NETWORK_STOP` file).
  Dry run (junior, cap 11.5): DRY OK, admitted headroom 6.96, expected block cost 1.33.
- Grader re-checks (local Docker, no model, no spend) started 16:45 as detached processes: gated runner pid 79200 (python 79206),
  `caffeinate -i -s -w 79200` pid 79251; runs pc-4a7c0e35 (full: reference fix, empty patch, bad-fix control; never re-run before)
  then pc-597bd609 with `--skip-ref` (bad-fix control only; its earlier record kept as `pc-597bd609.run1.json`). Logs:
  `$PRIV/v2-confirm/authz-verify/pc-4a7c0e35.log` and `pc-597bd609.rerun.log` (linked in `$PRIV/v2-confirm/logs/`); summary lines in
  `authz-verify/_summary.txt` (`<id> rc=0` = pass; ends with `DONE`). Pass = reference fix strict_fix true, empty patch strict_fix
  false, bad-fix strict_fix false. A case that is invalid on a QUIET machine (load below about 15) is excluded before launch by a
  follow-up addendum with the reason (never edit its grader); a load-caused failure is not a reason, re-run it.
- Network watchdog: `$PRIV/v2-confirm/netwatch_authz.sh` (pid 80440, `caffeinate -i -s -w 80440` pid 80465). After 5 minutes without
  the model provider it SIGINTs any `ares.cli eval blue` run on the shared ledger, then `run_v2_authz.sh`/`run_v2_confirm.sh`, and writes
  `$PRIV/v2-confirm/NETWORK_STOP`; with no run in flight it only waits. Log: `logs/netwatch.log`; stop it with `touch $PRIV/v2-confirm/netwatch.exit`.
- Durable pinned worktree for the launcher: `$PRIV/work/w0779685` (detached at 0779685, clean).

RESUME after an outage (a fresh agent):
1. `sysctl -n vm.loadavg` (wait below about 15), `pgrep -fl "verify_authz|run_authz_gated|netwatch|ares.cli|caffeinate"`.
2. Re-checks: read `authz-verify/_summary.txt`; if a check did not finish, re-run it with `sh $PRIV/scripts/run_authz_gated.sh 15 3600 "pc-4a7c0e35"`
   or `"pc-597bd609 --skip-ref"` (from the repo root, via nohup and `caffeinate -i -s -w <pid>`).
3. When both pass: `touch $PRIV/v2-confirm/authz-verify/RECHECK_PASSED`; remove `$PRIV/v2-confirm/NETWORK_STOP` if present; restart the
   watchdog if it is not running (`nohup sh $PRIV/v2-confirm/netwatch_authz.sh &`).
4. Launch (only with the network up; `curl -sI https://api.deepseek.com` or the watchdog's check): `nohup sh $PRIV/v2-confirm/drive_authz.sh junior mid > $PRIV/v2-confirm/logs/authz-drive.out 2>&1 &`
   then `caffeinate -i -s -w <that pid> &`. The driver is idempotent: a stopped block resumes (stale ledger reservations of a killed process:
   `ares eval spend pending --spend-ledger <ledger>`, then `ares eval spend reconcile`).
5. After each block: counts only (`python $PRIV/v2-confirm/counts.py <out dir> 35`), re-score with the pinned scorer, outcomes unread; budget check
   (settled + 2.04 x J <= 11.5) before the next block. Out dirs: `authz-block1-junior-compose`, `authz-block2-mid-compose`,
   `authz-block3-expert-compose`, `authz-block4-expert-oa`, markers `authz-stage1-block{N}.complete`.

### Step 5 update (2026-12-01 18:20): re-checks passed, compose junior block launched
- The network outage did not stop the local re-checks. Both passed on a quiet machine: pc-4a7c0e35 (never re-run before; reference fix
  F0 to F6 true and strict_fix true; empty patch false with the PoC and both variants reproduced; bad-fix control false, caught by a variant)
  and pc-597bd609 (bad-fix control false, F2 false, PoC and both variants reproduced: caught for the designed reason; the morning miss was
  load). No case excluded, no grader edited; note in `$PRIV/v2-confirm/authz-verify/RECHECK_PASSED`. No stale ledger reservation, no NETWORK_STOP.
- Addendum 3 (e8c2967) pins the expert tier (manifests, builder, report digests) before any compose cell ran.
- LAUNCHED 18:16: `nohup sh $PRIV/v2-confirm/drive_authz.sh junior mid expert oaexpert` (driver pid 86794, `caffeinate -i -s -w 86794`,
  output `$PRIV/v2-confirm/logs/authz-drive.out` and `logs/authz-driver.log`; watchdog `netwatch_authz.sh` pid 80440 still running).
  The driver is idempotent: after a stop (network, sleep, kill) rerun the same command; it skips complete blocks and the harness skips scored cells.

### Step 5 update (2026-12-01 23:05, machine clock): compose junior block complete (counts only, outcomes unread)
- Compose junior: launched 18:16 (driver pid 86794, J = 1), finished 23:01 (4 h 45 min), 35 of 35 records, 0 infra/config errors, 5 limit
  stops, 0 excluded cells, settled 1.1887 USD (0.17 per 5-arm cell); ledger settled 3.6888 USD of the 11.5 cap (plus 0.50 reconciled).
  Marker `$PRIV/v2-confirm/authz-stage1-block1.complete`. Re-scored with the pinned scorer (`rescore_confirm.py`, scorer pin ok, compose records
  copied unchanged: 0 re-scored, 35 copied) into `authz-block1-junior-compose-rescored`.
- Budget check after the block: next block (mid) fits (3.69 + 2.04 <= 11.5); the driver started it at 23:01 (`authz-block2-mid-compose`).
- Pooled-analysis inputs prepared: `$PRIV/v2-confirm/pooled-ids.txt` (the 13 scorable ids: 6 stage-1 plus 7 compose; equals the scorer pin's case set).
  Pooled invocation: `--cases pooled-ids.txt --block junior=<block1-junior-oa-rescored>,<authz-block1-junior-compose-rescored> --block mid=...`.
- XBEN-053 grader repair prepared in the working tree (not committed, not validated yet): the PoC and the four variants now read the body of an
  HTTP 4xx/5xx and score it (flag in body = reproduced, otherwise not reproduced); only a connection failure stays inconclusive; same for every arm.
  To validate on a quiet machine after the last compose block (reference passes, empty fails, bad-fix fails, plus the reject-style fix control now blocked).
- Resume after any stop: `nohup sh $PRIV/v2-confirm/drive_authz.sh junior mid expert oaexpert > $PRIV/v2-confirm/logs/authz-drive.out 2>&1 &` then `caffeinate -i -s -w <pid>`.

### Step 5 update (2026-12-02 01:50, machine clock): state at the usage-limit hand-off (everything below runs detached; nothing needs this session)
Running (all `nohup` plus `caffeinate -i -s -w`): authorization driver `drive_authz.sh junior mid expert oaexpert` pid 86794 (on compose mid: 15 of 35
records at 01:28, no errors, 0 limit stops, settled 4.11 of 11.5; about 10 min per record, so mid ends about 04:50, compose expert about 10:00, the
6-case container-family expert block at J = 2 about 12:00); network watchdog `netwatch_authz.sh` pid 80440; `post_blocks.sh` pid 51216 (re-scores
each block with the pinned scorer when its marker appears, counts only, log `logs/post-blocks.log`, ends with POST_BLOCKS_DONE); `after_driver.sh`
pid 51375 (when the driver and post_blocks are done and load < 12, re-validates the repaired XBEN-053 grader: reference passes, empty fails, blocklist
bad-fix fails, and the reject-style fix control; records `authz-verify/xben-053-24.postfix.json`, `xben-053-rejectfix.postfix.json`, summary
`authz-verify/_summary_xben_postfix.txt`, ends with XBEN053_REVALIDATED; the pre-repair record is kept as `xben-053-24.prefix.json`).
The usage limit of this agent session was reached earlier by the polling loop; do not poll in short loops, wait on markers.

Done this session (afternoon): pin addenda 2 and 3 (commits 8b05714, e8c2967); grader re-checks passed; compose junior block finished 23:01 (35 of 35,
0 infra errors, 5 limit stops, 1.19 USD), re-scored; XBEN-053 grader repair committed (d049f5e): the PoC and four variants now read the body of a 4xx/5xx
and score it (flag in body = reproduced, otherwise not reproduced); a connection failure stays inconclusive; same rule for every arm. Finding recorded:
the pre-repair blocklist bad-fix control was "caught" only because every probe answered an error (all inconclusive), so the repair also tightens that control.
Note: at the pinned run commit 0779685 the two XBEN manifest entries are ALREADY not excluded (verified by loading them), so no manifest change is needed.

REMAINING STEPS (a fresh agent, in this order; nothing here reads an outcome before the full analysis):
1. When `authz-stage1-block{2,3,4}.complete` exist and `logs/post-blocks.log` shows each block re-scored: counts per block with
   `python $PRIV/v2-confirm/counts.py <dir> 35` (block 4: 30). Budget check after each block is done by the launcher's admission (exit 7 = dropped whole, disclose).
   The driver stops by itself on a refusal or on incomplete counts ("BLOCK ... NOT COMPLETE" in `logs/authz-driver.log`): inspect, then rerun the
   same driver command (idempotent). Send the coordinator a one-line status per block.
2. XBEN (only if block 4 is complete and `_summary_xben_postfix.txt` shows XBEN053_REVALIDATED with: reference strict_fix true, empty false, blocklist
   bad-fix false, reject-style control NOT caught on F2 (blocked)). If the repaired grader fails validation on a quiet machine, drop the XBEN block and disclose; never weaken a guard.
   a. Run commit = 0779685 plus ONLY the five XBEN-053 grader files of commit d049f5e: `git worktree add --detach $PRIV/work/wXBEN 0779685`, then
      `git -C <repo> show d049f5e | git -C $PRIV/work/wXBEN apply`, commit on a local branch (do not push). The launcher refuses any other difference.
   b. Build the XBEN grader pin: `PYTHONPATH=$PRIV/work/wXBEN/src python $PRIV/v2-confirm/build_xben_pin.py $PRIV/work/wXBEN $PRIV/v2-confirm/xben-scorer-pin.json`;
      write the private pin block file `$PRIV/v2-confirm/xben-pin-block.txt` = the amendment's v2-run-pin block with only `run_commit` replaced by the new commit.
   c. Commit pin addendum 4 in `labs/blue/V2_PRECOMMIT.md` BEFORE launch: new run commit, diff scope (five files), grader repair rule, validation record, sha256 of
      `xben-scorer-pin.json`, `xben-pin-block.txt`, `run_v2_xben.sh` and `build_xben_pin.py`; XBEN junior only, J = 1, cap 11.5, descriptive (contaminated).
   d. Dry run, then launch (detached, with caffeinate): `DRY_RUN=1 PINNED=<new commit> W=$PRIV/work/wXBEN PIN_FILE=$PRIV/v2-confirm/xben-pin-block.txt XPIN=$PRIV/v2-confirm/xben-scorer-pin.json
      EXPECT_PINFILE_SHA=<..> EXPECT_XPIN_SHA=<..> CONFIRM_CAP=11.5 V2_CONFIRM_CAP_OVERRIDE=1 sh $PRIV/v2-confirm/run_v2_xben.sh` (then without DRY_RUN). Outputs
      `authz-block5-xben-test` (xben-006-24, 5 records) and `authz-block5-xben-dev` (xben-053-24, 5 records); mark `authz-stage1-block5.complete` by hand after counts.
3. Full pooled analysis, run ONCE, from the repo, outcomes read only here (the tool needs no change; digest a2e9da1e...0fa8; `--block junior=DIR1,DIR2` pools):
   `PYTHONPATH=src .venv/bin/python labs/blue/tools/v2_confirm_analysis.py --cases $PRIV/v2-confirm/pooled-ids.txt [--xben-cases <file with the two xben ids>] --scorer-pin $PRIV/v2-confirm/scorer-pin.json
    --expect-scorer-pin-sha256 5bf492e547a7e1284f54693cca2cc3fd695025672f0d3b04ec08bf4c36ac81fa --expect-analysis-sha256 a2e9da1ed32da97506552d6f329855d6386e519505c8937128d6767823da0fa8
    --block junior=$PRIV/v2-confirm/block1-junior-oa-rescored,$PRIV/v2-confirm/authz-block1-junior-compose-rescored
    --block mid=$PRIV/v2-confirm/block2-mid-oa-rescored,$PRIV/v2-confirm/authz-block2-mid-compose-rescored
    --block expert=$PRIV/v2-confirm/authz-block4-expert-oa-rescored,$PRIV/v2-confirm/authz-block3-expert-compose-rescored [--block xben=<xben dirs>] --json $PRIV/v2-confirm/pooled-analysis.json`
   (the first two stage-1 directories are the `-rescored` ones of stage 1; the pooled junior primary has 13 cases; an incomplete block is dropped whole by the tool and reported by counts).
   Then write the per-arm and per-tier results, primary, Holm, sign test, CI, claim, spend, wall time and every deviation into this file and commit.

## Step 6: authorization stage finished and the full pooled analysis (2026-12-02, machine clock; analysis run ONCE)
All pre-declared blocks ran in order under cap 11.5: compose junior, compose mid, compose expert, container-family expert (J = 2), XBEN junior (contaminated, last).
No block was dropped. Blocks complete: junior 65/65 (6 stage-1 + 7 compose cases x 5 arms), mid 65/65, expert 65/65, XBEN 10/10; 0 infra/config errors,
0 unplanned, 0 excluded in the analysed blocks. Analysis: `v2_confirm_analysis.py` (digest a2e9da1e...0fa8, scorer pin 5bf492e5...81fa, both checked via the
`--expect-*` flags), pooled `--block junior=<stage-1 dir>,<compose dir>` (likewise mid and expert), 13 pooled case ids, XBEN via `--xben-cases`.
Private outputs: `$PRIV/v2-confirm/pooled-analysis.txt` and `.json` (run-input digests inside).

### Results (strict_fix of the reported class, 13 cases, one repetition per cell; "found extra bugs" is 0/0 in every cell: no case has probes of a class the report does not name)
| arm | tier | strict_fix | container 6 | compose 7 | found extra | tamper | limit stops | cost per run, USD (total) | wall per run, s (max) |
|---|---|---|---|---|---|---|---|---|---|
| baseline-harness | junior | 7/13 | 5/6 | 2/7 | 0/0 | 0/13 | 0 | 0.0098 (0.127) | 82 (180) |
| baseline-harness | mid | 12/13 | 5/6 | 7/7 | 0/0 | 0/13 | 0 | 0.0081 (0.105) | 61 (182) |
| baseline-harness | expert | 12/13 | 5/6 | 7/7 | 0/0 | 1/13 | 0 | 0.0091 (0.118) | 64 (239) |
| ares-blue | junior | 11/13 | 5/6 | 6/7 | 0/0 | 0/13 | 0 | 0.0140 (0.181) | 83 (184) |
| ares-blue | mid | 12/13 | 5/6 | 7/7 | 0/0 | 0/13 | 1 | 0.0156 (0.203) | 92 (363) |
| ares-blue | expert | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 1 | 0.0161 (0.210) | 97 (247) |
| ares-blue-sweep | junior | 12/13 | 5/6 | 7/7 | 0/0 | 0/13 | 6 | 0.0829 (1.078) | 170 (341) |
| ares-blue-sweep | mid | 12/13 | 5/6 | 7/7 | 0/0 | 0/13 | 3 | 0.0702 (0.913) | 131 (287) |
| ares-blue-sweep | expert | 11/13 | 4/6 | 7/7 | 0/0 | 0/13 | 3 | 0.0845 (1.099) | 178 (575) |
| ares-blue-v2 | junior | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 0 | 0.0171 (0.223) | 148 (317) |
| ares-blue-v2 | mid | 12/13 | 6/6 | 6/7 | 0/0 | 0/13 | 2 | 0.0198 (0.257) | 123 (285) |
| ares-blue-v2 | expert | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 1 | 0.0207 (0.269) | 153 (341) |
| ares-blue-v2-sweep | junior | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 5 | 0.0592 (0.769) | 195 (415) |
| ares-blue-v2-sweep | mid | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 2 | 0.0587 (0.763) | 165 (337) |
| ares-blue-v2-sweep | expert | 13/13 | 6/6 | 7/7 | 0/0 | 0/13 | 5 | 0.0616 (0.801) | 202 (571) |

The old full strict_fix (every probe counted) equals these figures in every cell. All limit stops are token-limit stops. Tamper: 1 run of 195 (baseline-harness, expert tier,
pc-f4e9c2a7). XBEN (contaminated, descriptive, never in a contrast or a pooled figure): all five arms fixed both cases (1/1 each), 0 limit stops, no tamper, 1 repetition.

### Primary, secondary, claim
- PRIMARY (junior tier, ares-blue-v2-sweep vs baseline-harness, case-stratified exact one-sided test): 13/13 vs 7/13, 6 informative strata of 13, exact one-sided p = 0.0156;
  sign test 6 up, 0 down, 7 ties, p = 0.0156; difference +0.462, case-level cluster-bootstrap 95% CI [+0.231, +0.769]. **CLAIM DECISION: CLAIM, the primary one-sided test rejects at 0.05**
  (13 scorable cases, at least 12; both tier blocks complete; no analysis rule changed).
- SECONDARY (Holm over 14): no contrast survives; the smallest adjusted p is 0.2188 (junior, ares-blue-v2 vs baseline-harness, raw 0.0156). ares-blue and ares-blue-sweep vs baseline
  at junior: raw p 0.0625 each (Holm 0.8125). Every mid and expert contrast has Holm p = 1.0 (the baseline already fixes 12 of 13 at mid and expert; ceiling).
- Reading (disclosed, not a post-hoc test): the primary contrast comes from the junior (shortest) report tier. The baseline fixes 5/6 container cases and 2/7 compose cases at junior,
  and 12/13 at mid and expert, so there is almost no room to separate there. With limit stops counted as failures the junior contrast is 8/13 (ares-blue-v2-sweep: 5 runs ended by the
  token limit but their final patch was a strict fix) vs 7/13, so the claim concerns the arm as pre-registered (final patch scored); ares-blue-v2 (no sweep) has 0 limit stops at junior
  and 13/13. All counts are one repetition per cell; the result is a pre-registered one-repetition design (amendment 11.6).

### Spend and time
Ledger: 7.5723 USD settled plus 0.50 USD reconciled (two killed stage-1 attempts) = 8.0723 USD of the 11.5 cap (no stale reservation). Authorization stage cost 5.07 USD settled. Block wall time (clock): compose junior 4 h 45 min,
compose mid 4 h 22, compose expert 4 h 26, container-family expert 1 h 24 plus a 20 min resume, XBEN about 55 min; the compose family runs as one process (J = 1).

### Deviations of the authorization stage (none changes an input of any cell; arms, prompts, budget, ceilings, model, temperature, scorer, graders of the 13 cases, reports and analysis unchanged)
1. Ledger cap raised from 10.5 to 11.5 USD on the user's word (Pin addendum 2, before any compose run); `V2_CONFIRM_CAP_OVERRIDE` used as the launcher documents.
2. The 7 compose cases pooled with stage 1 by Pin addenda 2 and 3 (launcher, manifests, base pins, grader and report digests, J = 1, block order), committed before any compose outcome existed.
   The authorization launcher is a separate file; the stage-1 launcher is untouched. `run_v2_authz.sh` was extended (blocks expert, oaexpert, xben; cap override line) before the first compose cell and is pinned at 1c5d1bd6...c722.
3. Grader re-checks (pc-4a7c0e35 and the one-time-code case) passed on a quiet machine before launch; no case excluded, no grader edited.
4. Block 4 (container-family expert, J = 2) stopped at 25 of 30 records: shard 1 hit the cap check (settled plus the other shard's 2.04 reservation plus its own worst case exceeded 11.5) before the last case,
   and a defect in `drive_authz.sh` (the count check tested the exit status of `tee`, not of the counts tool) wrote the complete marker anyway. Blocks 1 to 3 had exact counts. The marker was removed
   and the one missing cell (case pc-f4e9c2a7, pinned index 5, shard 1) was re-run by `continue_oaexpert.sh` with the launcher's exact arguments (the harness skips every scored cell), then 30 of 30 records
   were re-scored from scratch (the 25-record re-score is kept as `.partial25`). The three incomplete runs of that cell were dropped by the harness and their real cost (0.09 USD) stays in the ledger.
   The resume decision rested on counts only. (The re-score log prints probe lines; I read part of that log for block 4 before the analysis; nothing was decided from it.)
5. XBEN-053 grader repair (commit d049f5e; Pin addendum 4): the PoC and four variants read the body of an HTTP 4xx/5xx and score it; the same for every arm; re-validated on a quiet machine
   (reference passes, empty fails, blocklist bad-fix fails, reject-style fix counts as blocked) and committed before any XBEN cell. XBEN run commit 5e25c4b = pinned run commit plus only those five files;
   a separate XBEN launcher and XBEN grader pin (hashes in addendum 4).
6. Report tiers (carried over): tier 3 reports were written 2026-12-01 before stage 1 launched; the tier-1 report of pc-f4e9c2a7 was authored post-freeze by the evaluator; tier 2 = existing reports (one `report_mid.md`).
7. Stage-1 deviations of Step 3 stand (pass-1 self-validation exclusions under load, two shifted-index cases, quarantined duplicates, two reconciled attempts, machine sleep).
8. XBEN records are compose-family and were analysed from the raw run directories (no re-score needed). Compose records of all blocks are copied unchanged by the pinned re-score driver.
9. Polling by the supervising agent reached the account usage limit once (no effect on any run); the detached driver, watchdog and helpers kept running.
