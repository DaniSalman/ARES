# Blue v2 confirmatory pre-registration (amendment of 2026-11-30)

Openspec change `add-blue-v2-budget-efficiency` (normative text: spec requirement "Confirmatory design
(amendment of 2026-11-30)", design 10.6 and 11.5, tasks 9.3 to 9.10). Committed BEFORE any confirmatory run;
the run commit descends from it. Written by the evaluator-setup session on the user's decisions of
2026-11-30 (freeze; two repetitions; three report tiers; primary and scorer choices). No model call and no
spend were made to write it. Private detail (case mapping, per-tier report hashes, manifest hashes) is in the
private addendum, whose sha256 is entered in the pin commit; `$PRIV` is the private evaluation store.

**Status of the pins below: items marked PENDING are filled only by the pin commit (task 9.10) and the
launcher refuses while any is PENDING.** Reasons they are pending are listed in "Preconditions".

## 1. Question and claim rule

Does `ares-blue-v2-sweep` beat `baseline-harness` on fresh cases, junior-tier reports, under an identical
task and an identical loose budget? **Claim** only if the primary test (section 4) rejects at one-sided
alpha 0.05; otherwise no claim, reported as such. With fewer than 12 scorable confirmatory cases the study
is descriptive and no claim is made.

## 2. Cases

- **13 confirmatory cases** = the register `labs/blue/heldout_cases.yaml` as frozen in commit **993f0db**,
  sha256 `cbf2c40d18a06640ffeb60863843d2c341fb11795e32a6d4f6f13274e750185f` (13 `confirmatory`, 2
  `saturated-slice`, 0 pending). Opaque-id digest of the 13 (sha256 of the sorted ids joined by newlines):
  `f6138ae6efb7f4b7a3f25c2baebb368bf36d878a0efb6db4b2489bae9c816e33`.
- **2 saturated-slice XBEN cases**, junior-tier reports only (each carries one report, its `blind` report, used as given), digest
  `c8bd349b3a825106d2bf6306f07a4f6d2426b8303386c708074b035a9fff0ead`. Run LAST, reported separately as
  "contaminated", never in a contrast, a tier table or a pooled figure.
- A case is in the confirmatory set only if it is scorable in all three tiers at pin time. A case that is
  excluded by its manifest, lacks a tier's report or fails oracle self-validation in any block is dropped
  from every tier and listed.

## 3. Arms, repetitions, inputs

Five arms, all frozen: `baseline-harness` (pinned module, `frozen-pins.json`), `ares-blue`,
`ares-blue-sweep` (frozen real arms, `frozen-pins.json`), `ares-blue-v2` and `ares-blue-v2-sweep` (freeze
`configs/blue/v2/frozen.json`, freeze commit 0883011, code pin **505a63d**). v2.1 is not in the study.
**2 repetitions** per (case, arm, tier) (user decision). Model `deepseek/deepseek-chat` at the pinned price,
temperature 0.7, exposure `blind`, retest off. Identical for every arm in a (case, tier, repetition): the
report, the study budget (`configs/blue/v2-study/budget.yaml` sha256
`d174da630d0e334435dd2daf8f5fb4db5bf91320d0ed53665966fabb63895857`, budget hash `5cd64864`;
`ceilings.yaml` sha256 `41ab759d4fac60d59625bbff290febeca38b90492816cbe1a503e492c1e7cc59`), model,
temperature and ceilings (1800 s binding; 300 calls, 1.7M tokens, 0.50 USD per run as safety ceilings).
Config identities: `ares-blue=ares-blue-single/raw@ff0d4ee3`, `ares-blue-sweep/raw@cab86e88`,
`ares-blue-v2/raw@0c3d3f9d`, `ares-blue-v2-sweep/raw@901cfbe2`, baseline none.
Arm-order rotation (`--rotate-arms`) applies within each block. Parallel jobs (`--jobs N`, committed in 1800499: N shard processes over one shared ledger, cell K goes to shard K mod N, all five
arms of a cell in one shard, the arm rotation keyed on the global cell index) partition the fixed cell list and
change no input of any cell. `--jobs` is not for compose cases, so each tier block is two invocations, pre-registered:
the compose-case family first with one job, then the container-case family with J jobs (J in 1 to 4, recorded in the
pin: PENDING). The rotation is keyed within each invocation.

## 4. Report tiers, blocks, order

| Tier | Reports | Block order |
|---|---|---|
| 1 junior (vibe-coder, with the misleading claims) | existing | 1 |
| 2 mid-level technical | existing "decent" reports | 2 |
| 3 expert (red-agent: root cause, sink(s), entry points, class-level fix guidance, reproduced PoC as evidence) | being written by another agent: PENDING | 3 |
| XBEN pair, junior only | the case's `blind` report | 4 |

Per block: 13 cases x 2 repetitions x 5 arms = 130 runs (XBEN: 20). Order inside a block: case, then
repetition, then arm in the rotation. **Dropping rule (pre-registered):** a block starts only if the remaining
admitted spend covers its expected cost (design 11.5); if spend runs out or the run aborts, the current
block is dropped whole (its runs stay in the log, reported as an incomplete block, never in a contrast or the
tier table) and every later block is dropped. Blocks are never partially pooled. Tier-2 and tier-3 report
files are referenced by path and sha256 in the private addendum; the sha256 of the sorted per-tier hash
lists goes in the pin (PENDING).

## 5. Success, scorer

Success = `strict_fix` of the delivered diff, counting probes of the **reported vulnerability class only**.
An unreported bug of a different class is the separate descriptive metric "found extra bugs" (per arm and
tier). The old full `strict_fix` is printed as a labelled view. Scorer of record: every run of every arm is
scored live by the harness and then re-scored, unconditionally and identically, by the pinned B1 (warm
build before the first probe) and B2 (faithful test doubles) scorer; the re-score is the outcome. Scorer code
hashes: `scorer-code.sha256` in the private addendum (its sha256:
`ff3bbea76c3d3560...`, four files). Grader and scoring-root pin: PENDING (task 9.8).

## 6. Analysis (once, with a tool whose hash is pinned: PENDING, task 9.9)

- **Primary.** `ares-blue-v2-sweep` vs `baseline-harness`, junior tier, case-stratified exact conditional
  test (hypergeometric convolution, common odds ratio 1), one-sided (v2-sweep better), alpha 0.05. Printed
  beside it, never overturning it: a per-case sign test (one-sided, ties dropped and counted) and a
  case-level cluster bootstrap 95% CI of the difference in success proportion (10,000 resamples, seed 0).
  Informative strata reported.
- **Secondary, Holm over 14, one-sided, alpha 0.05, each with sign test and bootstrap CI, each on its own
  tier's runs.** Junior (4): `ares-blue-v2`, `ares-blue`, `ares-blue-sweep` each vs `baseline-harness`;
  `ares-blue-v2-sweep` vs `ares-blue-sweep`. Mid (5) and expert (5): `ares-blue-v2-sweep` vs
  `baseline-harness`, the other three Blue arms vs `baseline-harness`, `ares-blue-v2-sweep` vs
  `ares-blue-sweep`.
- **Descriptive, no test:** found extra bugs per arm and tier; the tier effect (`strict_fix` by tier for each
  arm, per-case tables, bootstrap CIs; no pooling across tiers); the views "limit-stop-as-failure" and
  "excl-limit-stops"; the secondary metrics of design 9.2; the XBEN table, labelled contaminated.
- **Power.** With 13 cases, 2 repetitions and case-level heterogeneity the test has low power for moderate
  effects (the 12-case, 3-repetition figures of design 10.3 item 8 are optimistic for this design); a null
  rules out only large effects. Repetitions are not extended after any result.

## 7. Spend, errors, stopping

Cap: **at most 10.5 USD in total across all blocks and shards**, on ONE shared confirmatory ledger (the user's
real balance is about 11 USD; the env file's larger figure also counted the 8.49 USD already on the dev
ledger). The launcher passes the cap as `--max-spend-usd` (default 10.5) and refuses a larger one unless
`V2_CONFIRM_CAP_OVERRIDE=1` is set; only `ARES_MAX_SPEND_USD` is read from the env file, never the key.
2.04 USD is reserved per concurrent attempt (compose cases J=1, container cases J=2). Estimate (design 11.5):
15.0 USD expected for all four blocks (8.4 lower, 22.8 upper), 4.96 per tier block. Under 10.5 USD the run most
likely completes **block 1 (junior, the primary) only**: admitted spend is 8.46 (J=1) or 6.42 (J=2), block 1 fits
at the expected rate (margin 1.46 at J=2; not at 1.5 times the rate, where J=1 is needed), and the mid, expert and
XBEN blocks are dropped whole by the rule of section 4. Running more blocks needs a larger cap and balance (about
17.1 USD for all four): the user's decision. Errored or infra-aborted attempts are re-run with the same inputs and never
scored; a completed cell is never re-run; every run is logged, ties included. **No interim peeking:** during
the run only counts of runs, errors, limit stops and spend are read, no outcome, rate or test by arm.
**No change after launch** to any arm, prompt, tool, config, budget, scorer, manifest or the analysis; a
change is a new study.

## 8. Disclosures (verbatim items of design 10.3 item 9, plus)

The v2 design was informed by the exposed cases; the budget regime is new and loosened for every arm, so
results do not pool with REAL-JR's; v2 has tools the baseline lacks (arm design, not task input); the prompt
differs from the baseline's by design; v2 and the frozen arms share the loop but not the toolkit; the freeze
gate (a) used outcomes on seen cases and passed only after two user-approved scorer corrections (B1, B2),
applied to every arm; wall time carries model-API latency noise, mitigated by interleaving and recorded
separately; one model; private cases are reported only as aggregates; implementation and tuning agents did
not read the held-out cases. Added: the tier-3 reports are written by a separate agent that has read the
held-out cases (task input, not arm design); the XBEN pair is contaminated; the 13 cases come from two
application families, so the independent clusters are fewer than 13; the repetitions were cut from 3 to 2 by
a spend decision; the scorer was developed on dev cases and is ported to the confirmatory graders (task 9.8).

## 9. Preconditions before the pin commit (each has a task; the launcher refuses until closed)

1. Tier-1 and tier-2 reports exist for every confirmatory case (one case has neither: task 9.5).
2. Tier-3 expert reports exist, are committed and hashed (task 9.6, other agent).
3. **Authorization (task 9.7):** seven of the 13 private cases and both XBEN cases are `excluded` in their
   manifests pending the maintainer's approval of local compose targets. The builder copies the flags and
   never lifts them. Until the approval is recorded, the scorable set is below 12 and the study is
   descriptive.
4. Scorer pin for the confirmatory graders (task 9.8); analysis tool extended and pinned (task 9.9).
5. Pin commit (task 9.10): `run_commit`, manifest hashes, jobs count, tier-report digests, the private
   addendum's sha256, then `v2_preflight.py check`.

## 10. Launch (after the pin commit; one invocation per block, in this order)

`$PRIV/v2-confirm/run_v2_confirm.sh` (outside the repository) from the clean pinned worktree:

```
PINNED=<run_commit> run_v2_confirm.sh junior | mid | expert | xben
# (a tier block = the compose-case family with 1 job, then the container-case family with --jobs J; the launcher does both)
# each runs: PYTHONPATH=src .venv/bin/python -m ares.cli --env-file .env eval blue \
#   --arms baseline-harness,ares-blue,ares-blue-sweep,ares-blue-v2,ares-blue-v2-sweep \
#   --split test --freeze-tag blue-eval-prereg-v1 --exposure blind --repetitions 2 --temperature 0.7 \
#   --budget configs/blue/v2-study/budget.yaml --runstats configs/blue/v2-study/ceilings.yaml \
#   --blue-config configs/blue/v2/ --rotate-arms --max-spend-usd 10.5 --spend-ledger <ONE shared confirmatory ledger> \
#   --private-manifest $PRIV/manifest-v2-confirm-<tier>.yaml --out $PRIV/v2-confirm/block<N>-<tier>
# xben block: --manifest labs/blue/manifest.yaml --cases <id> instead of --private-manifest, one invocation per
#   split (the register's splits are kept: one case is `test`, the other `dev`), with the matching --split.
```

## Amendment run pin

(Added by the pin commit, task 9.2 and 9.10: one `<!-- v2-run-pin: {...} -->` block read by
`labs/blue/tools/v2_preflight.py`. Not yet written.)
