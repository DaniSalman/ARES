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

