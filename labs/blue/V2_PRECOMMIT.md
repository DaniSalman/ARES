# Blue v2 confirmatory pre-registration (amendment of 2026-11-30)

Openspec change `add-blue-v2-budget-efficiency` (normative text: spec requirement "Confirmatory design
(amendment of 2026-11-30)", design 10.6 and 11.5, tasks 9.3 to 9.10). Committed BEFORE any confirmatory run;
the run commit descends from it. Written by the evaluator-setup session on the user's decisions of
2026-11-30 (freeze; two repetitions; three report tiers; primary and scorer choices). No model call and no
spend were made to write it. Private detail (case mapping, per-tier report hashes, manifest hashes) is in the
private addendum, whose sha256 is entered in the pin commit; `$PRIV` is the private evaluation store.

**Status of the pins below: items marked PENDING are filled only by the pin commit (task 9.10) and the
launcher refuses while any is PENDING.** Reasons they are pending are listed in "Preconditions".

**Amended 2026-12-01 (section 11, staged execution; user decisions of 2026-12-01):** the 2 repetitions run as two
stages, only the authorised cases and the junior and mid tiers are run first, stage 2 is pre-committed, and every
test is computed only on the complete data. Sections 1 to 10 are read through section 11: where they differ
(cases per block, "block 1 only", the 13-case drop rule, 2 repetitions at once), section 11 governs. No arm,
prompt, tool, config, budget, ceiling, scorer, grader, report or analysis rule changes.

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

## 11. Staged execution (amendment of 2026-12-01)

Written and committed BEFORE any confirmatory run, on the user's decisions of 2026-12-01 (run one repetition now,
shorten the wall time and parallelise as far as is safe, the mid tier is the existing "decent" reports). It
schedules the pre-registered cells and fixes which are run first. It changes no input of any cell.

**11.1 Stages and optional stopping.**
- **Stage 1 = repetition 1** (`--repetitions 1`), blocks junior then mid, on the AUTHORISED scorable cases only: the
  cases whose manifests carry no `excluded: true` flag. At the pin they are 6 (the container family); their opaque-id
  digest is `scorable_cases_sha256` in the pin. Stage 1 runs no expert block, no XBEN block and no compose case.
- **Stage 2 = repetition 2** (CANCELLED by 11.6 before any outcome was read; kept for the record): the same invocations resumed over the same `--out` directories with
  `--repetitions 2`. The harness' resume skips the stage-1 cells (a completed cell is never re-run) and runs the
  repetition-2 cells. Stage 2 is **PRE-COMMITTED to run regardless of any stage-1 result**, as soon as the balance
  allows (same cap, same shared ledger). No stage-1 result can start, stop, change or skip it. The study still has
  exactly 2 repetitions per (case, arm, tier); a third is a new study.
- **The PRIMARY test, the secondary family and every claim are computed only on the complete pre-registered data**
  (every planned cell of the block holds a scored run of both repetitions). Any stage-1 summary is labelled
  "INTERIM, DESCRIPTIVE ONLY": the analysis tool refuses a one-repetition input unless `--interim` is given, and
  then prints counts only (strict_fix of the reported class by arm and tier and per case, found extra bugs, tamper,
  limit hits, cost and wall time per run, every run listed, ties included) with NO p-value, sign test, contrast
  interval, Holm family or claim decision. Stage-1 numbers are never used to choose or change anything: the case set,
  the arms, the reports, the scorer, the analysis, the order or content of stage 2. During a stage only counts of
  runs, errors, limit stops and spend are read; the interim summary is read once, after both stage-1 blocks are complete.

**11.2 Cases excluded for authorization (task 9.7), the expert block and the XBEN pair.** Section 2's drop rule is
amended: a confirmatory case excluded by its manifest for the missing compose-target authorization is DEFERRED, not
dropped, and the expert and XBEN blocks are later stages. Each later stage is pre-declared here and runs the
IDENTICAL protocol of sections 3 to 8: the five frozen arms, both repetitions in the same two-stage way, the same
tier reports, budget, ceilings, model, temperature, scorer, graders and analysis.
- **Authorisation stage** (the 7 compose cases; the XBEN pair when run): runs only when the maintainer's approval is
  recorded (the exclusion is lifted in a reviewed change, never by this study's tooling), with the compose family
  at 1 job. Its runs are pooled with the same tier block only if the identical protocol was followed (the same pin,
  launcher and manifests-by-hash check, the same reports); otherwise they are reported apart and never pooled. The
  rule of at least 12 scorable cases applies to the pooled set: with the 6 authorised cases alone the study is
  descriptive and no claim is made, after both repetitions as well.
- **Expert block**: runs only when the expert reports exist and are hashed (task 9.6); its scorer-pin and manifest
  hash are added by a pin addendum before it runs; the analysis tool, scorer and graders are unchanged. Until it has
  run, the 5 expert contrasts count as p = 1 in the Holm family of 14 (the tool does this).
- Neither stage depends on any outcome.

**11.3 Mid tier.** Tier 2 = the existing "decent" reports, written before the freeze, disclosed as on the detailed
side of "mid-level technical". One case has no decent report: it uses its `report_mid.md` (disclosed). The reports
named `mid` that were written later for other cases are NOT used. The case-to-file mapping and the hashes are in the
private addendum; the sha256 of the sorted per-tier hash lists is `tier_reports_sha256` in the pin (tiers 1 and 2).

**11.4 Concurrency plan.**
- Blocks run one after the other: junior, then mid after the junior block is marked complete.
- Container family (all 6 authorised cases): `--jobs 2`. The user's rule: at most 3 jobs, and only if at most one
  authorised case is .NET, otherwise 2. All 6 authorised cases build with the same .NET toolchain image, so J = 2.
  J is recorded in the pin (`jobs`); the launcher refuses a larger J. Compose family (when authorised): 1 job (the
  harness does not run compose cases in shards).
- Cell K goes to shard K mod J; every arm of a cell runs in one shard; the arm order of a cell is the rotation keyed on
  the cell's global index in the invocation (stage 1: the case's position in the invocation; stage 2 with two
  repetitions: 2 x position + repetition). The rotation is a pure function of the arm list and the index, never of the
  job count, the clock or the scheduling; it changes the order of runs, no input.
- Stage 2 resumes with the same J (the harness refuses another). The repetition-2 cells have odd global indices, so at
  J = 2 they all fall to shard 1: stage 2 runs the container family effectively on one job and takes about twice the
  wall time of stage 1. This changes no input.
- Spend: ONE shared ledger, cap 10.5 USD (never overridden). Every concurrent attempt reserves 2.04 USD; a run is
  admitted only if settled spend plus all outstanding reservations plus its own worst case stay within the cap, so
  the headroom is cap - J x 2.04 - settled = 6.42 USD at J = 2 on an empty ledger. Expected spend (design 11.5, 0.1907
  USD per cell): 1.14 USD per block and stage (6 cells), 2.29 for junior and mid of one stage, 4.58 for both stages
  (upper bound at 1.5 times the rate 6.87). The launcher checks that the block's expected cost fits the headroom.
- Wall time (design 11.5: 27 to 37 minutes per cell serial): stage 1, 3 cells per shard per block, about 1.4 to 1.9 hours
  per block, 2.7 to 3.7 hours for junior and mid.
- An errored or infra-aborted attempt is re-run with the same inputs and never scored; a completed cell is never re-run.

**11.5 What stays as pre-registered.** Arms, frozen pins, budget and ceilings, model, temperature, exposure, retest off,
the scorer of record (B1 and B2 re-score), the grader pin, the reported-class rule, the analysis tool and its tests,
the 14-contrast Holm family, the disclosures of section 8. Added disclosures: the mid tier is the "decent" report
(detailed side), one case uses its `report_mid.md`; the study is descriptive until 12 cases are scorable; stage 1 is
read once as an interim, descriptive summary and decides nothing.

**11.6 Amendment of 2026-12-01 (second): one repetition is the complete design; stage 2 is cancelled.**
2026-12-01, user (maintainer) decision: repetitions = 1 is the complete design; stage 2 cancelled; decided before any
stage-1 outcome was read (only counts, errors, limit stops, spend and infra status had been seen).
- Section 11.1's stage 2 is cancelled, and every "2 repetitions" of sections 3, 6, 7, 11.1 and 11.4 reads "1
  repetition" from this amendment on: the planned cells are (case x arm x tier) at repetition 1, and a block is
  complete when each planned cell holds exactly one scored run (6 cases x 5 arms = 30 records per tier block at the
  pin). The pin's `repetitions: 2` and its `stages.2` entry are superseded; stage 1 was and is run exactly as pinned.
- The pre-registered analysis is unchanged and is computed once, on the complete stage-1 data, after both blocks are
  complete: the PRIMARY (one-sided case-stratified exact conditional test, junior tier, `ares-blue-v2-sweep` vs
  `baseline-harness`), the Holm family of 14 (the 5 expert contrasts stay p = 1 until an expert block runs), the
  per-case sign test and the case-level cluster bootstrap CI, as in section 6, on 1 repetition. It is the full
  analysis, not `--interim`; the "interim, descriptive only" label of 11.1 no longer applies to it. Stage-1 data had
  not been read when this was decided, so the decision cannot depend on an outcome.
- The study stays descriptive while fewer than 12 cases are scorable (section 11.5): with the 6 authorised cases no
  claim is made, whatever the p-value; a null rules out only large effects (section 6, power). A second repetition is
  not added after any result; a further repetition would be a new study.
- Tool change (the maintainer's decision, disclosed as a change of the analysis tool after launch): the analysis tool
  reads its design repetition count from the marker below and accepts `--repetitions 1` as the complete design only
  when exactly one such marker is present in this file (otherwise it keeps the design count 2 and refuses a
  one-repetition input without `--interim`); with the marker, `--interim` is refused for one-repetition data. Nothing
  else in the tool, the scorer, the graders, the manifests, the reports, the arms, the budget or the ceilings
  changes. Its new `analysis_sha256` is recorded in a follow-up commit, before the analysis is run.
- Later pre-declared stages (11.2, authorisation stage, expert block, XBEN) keep the identical protocol and now run
  one repetition each.

<!-- v2-repetitions-amendment: {"date": "2026-12-01", "repetitions": 1, "stage2": "cancelled", "decided_before_outcomes_read": true} -->

## Amendment run pin

The machine-readable pin (task 9.2) is one HTML comment block of JSON with the key `v2-run-pin`, read by
`labs/blue/tools/v2_preflight.py` and written by the pin commit (task 9.10), a follow-up commit that touches
only this file. It is not written yet. This prose does not use the block's literal marker, so the parser
finds exactly one block once the pin commit adds it.

### Pin (written by the pin commit, 2026-12-01; stages 1 and 2: tiers junior and mid, authorised cases)

<!-- v2-run-pin: {
 "amendment_commit": "7e1f3c7aad52e69a43fc6999b115f8773acc9b7c",
 "run_commit": "0779685220dced4e371981c6a37ec6d5bda1f698",
 "arms": [
  "baseline-harness",
  "ares-blue",
  "ares-blue-sweep",
  "ares-blue-v2",
  "ares-blue-v2-sweep"
 ],
 "config_identities": {
  "baseline-harness": null,
  "ares-blue": "ares-blue=ares-blue-single/raw@ff0d4ee3",
  "ares-blue-sweep": "ares-blue-sweep/raw@cab86e88",
  "ares-blue-v2": "ares-blue-v2/raw@0c3d3f9d",
  "ares-blue-v2-sweep": "ares-blue-v2-sweep/raw@901cfbe2"
 },
 "budget_hash": "5cd64864",
 "budget_sha256": "d174da630d0e334435dd2daf8f5fb4db5bf91320d0ed53665966fabb63895857",
 "ceilings_sha256": "41ab759d4fac60d59625bbff290febeca38b90492816cbe1a503e492c1e7cc59",
 "spend_cap_usd": 10.5,
 "repetitions": 2,
 "temperature": 0.7,
 "model": "deepseek/deepseek-chat",
 "exposures": [
  "blind"
 ],
 "min_cases": 12,
 "cases_sha256": "f6138ae6efb7f4b7a3f25c2baebb368bf36d878a0efb6db4b2489bae9c816e33",
 "jobs": 2,
 "stages": {
  "1": {
   "repetitions": 1,
   "blocks": [
    "junior",
    "mid"
   ],
   "cases": "scorable"
  },
  "2": {
   "repetitions": 2,
   "resume_of_stage": 1,
   "pre_committed": true,
   "blocks": [
    "junior",
    "mid"
   ],
   "cases": "scorable"
  }
 },
 "scorable_cases": 6,
 "scorable_cases_sha256": "ae3fff9cfbbb60c003f7104a222df7f2cda8a8f86de52d937b74206b7750c881",
 "tiers_pinned": [
  "junior",
  "mid"
 ],
 "manifests_sha256": "fbee9c2d7204eccbd3cc533a31c33fa1acfb3cbf323f810652e8c2f61b2f30f9",
 "tier_reports_sha256": "540032388579829f087ef3033618fabf7675bccf92352dd69b65dbfd17fc6ac8",
 "private_addendum_sha256": "5f4889340c0377434fcb5de3fec81e4a17145b84aca5830dd219d4a16eead50e",
 "scorer_pin_sha256": "5bf492e547a7e1284f54693cca2cc3fd695025672f0d3b04ec08bf4c36ac81fa",
 "grader_digest": "b59a5452121577fd030ae36640e7f56a4cc8cf90a8b550eda4da8b5ae18b16ac",
 "scorer_digest": "bbf307cafb727b22eb1dde953929d4254369b25ae2ea90c69659dc7bd0be6828",
 "analysis_sha256": "9259f31acfe05015e71d17bed96b2d6a0d04bbd32870a6701c5b4d715e1fd0a3"
} -->

The pin block holds only digests and counts. `jobs` is the container-family job count of section 11.4; `stages` the plan
of 11.1; `manifests_sha256` the digest of the private `manifests.sha256` (the junior and mid manifests, 13 cases each,
7 excluded, scorable set of 6 in `scorable_cases_sha256`); `tier_reports_sha256` the digest of the sorted per-tier
report-hash lists (tiers 1 and 2; tier 3 is a later stage); `private_addendum_sha256` the private addendum (report
mapping, scorable order). The scorer pin pins the B1/B2 scorer, the shared harness, the re-score driver, the manifest
validator, the manifest builder, the launcher, every confirmatory case's grader files and bad-fix controls (all 13 cases,
the excluded ones included), the oracle specs and the analysis tool by sha256. Live smoke test of the re-score driver
before the pin (a synthetic record, no model call, no spend): the pinned scorer path warms the build and scores.

Pin correction before any run (second pin commit): the launcher first refused a pin commit that differed from the run
commit in any file besides this one, which a shared branch with other sessions' commits cannot satisfy. The check was
reduced to "the pin commit descends from the run commit" (the run executes the worktree at the run commit, and the
preflight requires HEAD to equal `run_commit`); the launcher's hash, so `scorer_digest` and `scorer_pin_sha256`, changed
with it. Nothing else in the pin changed. No model call or spend had been made.

Second pin correction before any run: the first launch attempt stopped before any model call or spend (zero settled
USD, no run record; the shard logs hold only the refusal). The evaluator's N8 guard compared a test-split run's budget
with the dev screen's budget (hash 1fd29ee1) and refused the study's budget (hash 5cd64864, pinned above by sha256).
Commit 0779685 adds the harness option `--confirmatory-budget` (default unchanged: the dev screen's budget; the study
names its own pinned budget file; the run's budget must still hash equal to the named file, and any other budget is
refused) with tests. `run_commit` therefore moves from 7e1f3c7 to 0779685 (a descendant; `amendment_commit` stays
7e1f3c7: the amendment text is unchanged); the launcher passes the flag, so its hash, `scorer_digest` and
`scorer_pin_sha256` changed again. No arm, prompt, tool, config, budget, ceiling, scorer, grader, report or analysis
rule changed; the change is to a harness guard only.

### Pin addendum 1 (2026-12-01, amendment 11.6; before the complete analysis is run and before any stage-1 outcome is read)

The analysis tool changed once after the pin, as 11.6 says (commit 40e38fb: the design's repetition count is read from
the 11.6 marker, so one repetition is accepted as the complete design; tests added). Its digest over the analysis files
(`v2_scorer_pin.analysis_digest`) is therefore no longer the pin block's `analysis_sha256`; the value of record from
commit 40e38fb on is

`analysis_sha256 = a2e9da1ed32da97506552d6f329855d6386e519505c8937128d6767823da0fa8`

and the complete analysis is run with `--expect-analysis-sha256` set to it. Every other pin item (run commit, scorer and
grader pin, manifests, reports, budget, ceilings, config identities) is unchanged; the runs, the scorer and the re-score
use the run commit's tree, which does not contain the amended tool and is not affected. A `v2_preflight.py check` of a tree
after 40e38fb reports the analysis digest as differing from the pin block, by design; this addendum is its explanation.

### Pin addendum 2 (2026-12-01): authorization stage, pooling with stage 1, ledger cap 11.5, block order

Written and committed BEFORE any compose-case run and before any outcome of any compose case exists (stage-1 outcomes
were read once, as 11.6 records; nothing of the authorization stage has run). It exists because section 11.2 lets the
authorization-stage runs be pooled with the same tier block only if the identical protocol was followed (same scorer and
grader pin semantics, launcher and manifests checked by hash, same reports). Everything below is a hash or a fixed rule;
private detail stays under `$PRIV` and is named only by opaque id and digest here.

**What stays exactly as pinned (unchanged by this addendum).** Run commit `0779685220dced4e371981c6a37ec6d5bda1f698`,
pin commit `647a159386d611c2a767c0688c402a5823cc2f31`, the five frozen arms and their config identities, the budget and
ceilings (`budget_sha256`, `ceilings_sha256`), model, temperature 0.7, blind exposure, the scorer of record and the
scorer-and-grader pin (`scorer_pin_sha256` 5bf492e5...81fa; its per-case digests already cover the 7 compose cases'
grader files, bad-fix controls, oracle specs and target trees; the launcher runs the pin check on every launch), the
analysis tool (`analysis_sha256` a2e9da1e...0fa8, from Pin addendum 1: it already accepts several directories per tier,
`--block junior=DIR1,DIR2`, so no tool change is needed for pooling), one repetition (11.6), no arm, prompt, tool, budget,
ceiling, report or grader change.

**Pinned by this addendum (sha256).**

| item | sha256 |
|---|---|
| authorization launcher `run_v2_authz.sh` (its junior and mid branches carry the stage-1 launcher's checks; it adds the cap override line of the stage-1 launcher, bounded at 11.5, and the blocks `expert`, `oaexpert`, `xben`, which refuse until their own pin addenda exist) | `1c5d1bd68bf45f3ebe8ae2a7c0bb1ed28f322580524234c561fc1f8cd8bfc722` |
| authorization manifests record `manifests.authz.sha256` | `8d2351f950547bae534f94963590c651da12811098cd9576528d4a6654ad889e` |
| junior authorization manifest (7 compose cases, no exclusion) | `90764fe5061f6c9d25a6e1ca61774a89d948960a5a36d1937d8b9098cf692671` |
| mid authorization manifest (7 compose cases, no exclusion) | `1f0268a8c3444254bb814163a9d3b0ec08b132c6d005eea11cf72df308611716` |
| the 7 compose case ids (`authz-ids.txt`, also the scorable list) | `a117f827270140b451709eca775aad3fe3068257f42dbdcffcbe1881411d88b1` |
| manifest builder `build_authz_manifests.py` | `b23b921bb8de84370ddfa29997b6be53a719842283d30a31e3144bf659084b9b` |
| compose base-pins file `compose-base-pins.authz.json` (6 refs, machine-local image ids, never pulled; the launcher re-checks every ref equals the local image id) | `b24bf2445c0f361f0e36ad40652e699d7bf434d9b2493e7f27bae5a2e764f08d` |
| manifest validator `validate_manifests.py` (already in the scorer pin) | `f1fddd8dc76cf13b5553e0cb966505361cc28e221660aa214ea1ed3a8faf4edc` |
| grader digests of the 7 compose cases (sorted `id  digest` lines, each digest taken from the scorer pin) | `57031a2da93bd3898c487c88f98cb91c8cb7aa6136476deef45350bbdd2a67f5` |
| tier 1 (junior) reports of the 7 cases (sorted `id  sha256` lines; the files are the ones the manifests name) | `e4dbf80163f26ee3f208698a68129cdf45732149f9fd70a269a2b7303e7f8c13` |
| tier 2 (mid) reports of the 7 cases | `1a7dddb0b9379d5fbffa1aba7b393b463da784f507944be16b36e38c36c4f86b` |
| tier 3 (expert) reports of the 7 cases (written 2026-12-01 before any compose outcome; used only by the expert block) | `d9b0a7fd2b60457d37cdcb4b30eb468d50705f71b0f7f889401ec36a8085dfe6` |
| private report index (`report_tiers.yaml`) | `6e718a0a2447ea25592647fd00e5f49b190293cb8110d1a5d31f0972da4d3475` |

Per-case grader digests (the 7 compose cases, from the scorer pin): pc-279123a2 `093123de...fa7d`, pc-3c1d9f7a
`b432f9d2...de00de`, pc-4a7c0e35 `854ed930...a8b4`, pc-597bd609 `26064fce...cd40`, pc-6672baf7 `1cdad4ce...abab`,
pc-c37095cc `4241da1d...0f16`, pc-c64e0481 `a1f72863...5010`.

**Concurrency.** The compose family runs as ONE job (J = 1; the harness refuses `--jobs` for compose), one process, one
shared ledger. The container family (the expert block over the 6 stage-1 cases) runs at the pin's J = 2, as stage 1.

**Block order (fixed now; each block is launched only if the previous one is complete and admission allows it).**
1. compose junior (7 cases x 5 arms, 1 repetition), 2. compose mid, 3. compose expert, 4. container-family expert
(the 6 stage-1 cases, J = 2), 5. XBEN junior (the contaminated last block). The launcher refuses a block whose previous
block is not marked complete. A block that is not run, or that is refused by admission, is dropped WHOLE and disclosed,
and so is every later block (section 11.2 and the analysis tool's dropping rule). Blocks 3 to 5 need a further pin
addendum, committed before the block starts, for what they add (expert manifests and report hashes; for XBEN a run
commit at or after the manifest lift, the XBEN grader pin, and the grader repair decision below). Nothing in the order
depends on any outcome.

**Pooling and analysis.** After the blocks that ran, the analysis is run once, with the same tool and pin, over the pooled
tier blocks: `--block junior=<stage-1 junior dir>,<compose junior dir>` (and mid, expert likewise), `--cases` = the 13
pinned scorable ids (6 stage-1 + 7 compose), so the primary junior tier has 13 cases (at least 12: a claim is possible
under 11.5 only on pooled, complete data). A tier block is complete only if every planned cell (13 cases x 5 arms) holds a
scored run, otherwise it is dropped whole from the tests and reported by counts only; the primary test, the
Holm family of 14, the sign test and the bootstrap are unchanged. Case exclusions: none is planned; the two grader
re-checks of 2026-12-01 (reference fix passes, empty patch fails, bad-fix control fails, on a quiet machine) run before the
launch, and a compose case whose grader is found invalid on a quiet machine is excluded BEFORE the launch by a follow-up
commit with its reason (the grader is never edited to make it pass); a load-caused failure is not a reason.

**Ledger cap decision.** On 2026-12-01 the user (maintainer) said to go on, which raises the confirmatory ledger cap from
10.5 to 11.5 USD (still under the user's DeepSeek balance of 11.58 USD stated when about 1.06 USD had been spent; the
settled spend at this addendum is 2.5001 USD plus 0.50 USD reconciled, 3.0001 in all). The pinned `spend_cap_usd` 10.5 is
superseded by 11.5 for the authorization stage only; the cap is passed as `--max-spend-usd 11.5` and
`V2_CONFIRM_CAP_OVERRIDE=1` is used only as the stage-1 launcher documents it (a cap above 10.5, never above 11.5).
Admission is unchanged: a run is admitted only if settled spend plus every outstanding reservation plus its own worst case
(2.04 per job) stays within the cap, so the blocks run in the pre-declared order until admission refuses one. No arm,
prompt, budget, ceiling or report changes with the cap.

### Pin addendum 3 (2026-12-01): expert tier (blocks 3 and 4), committed before any expert cell runs and before any compose outcome exists

Adds what blocks 3 (compose expert) and 4 (container-family expert, the 6 stage-1 cases at J = 2) need and Pin addendum 2
did not pin. The tier-3 reports were all written on 2026-12-01 between 05:07 and 05:11 (machine clock), before stage 1 was
launched (05:37) and about eight hours before any stage-1 outcome was read (13:24); they are the defensive T3 design
(class-level statement, no payloads or exploit steps); tier 3 differs from tiers 1 and 2 only in the report file. The expert
manifests are derived by a private script from the stage-1 junior manifest (the report path is the only change; the 7
compose entries are lifted from exclusion in the authorization expert manifest exactly as for junior and mid), and the
launcher checks both hashes and the derivation on every launch. Tier 3 enters the analysis as the pre-registered expert tier
(5 contrasts, counted as p = 1 in the Holm family of 14 until a complete expert block exists, as the tool does).

| item | sha256 |
|---|---|
| expert manifest, stage-1 shape (13 cases, 7 excluded; used by block 4 with `--cases` = the 6 container cases) | `c51fbdc8bf6cd60cdd143cb8fe4b9d46e3132b75b6fe22afd8e8796cdf039f06` |
| expert authorization manifest (7 compose cases, no exclusion; used by block 3) | `104145c28f06d72268773869a551aded9756c79d8f0bad1240f845a4cfa0d782` |
| expert manifest record `manifests.expert.sha256` | `ec3debd64acad9832128ffe4d696e264d554bea8f93987830fab65358eafdddb` |
| expert manifest builder `build_expert_manifests.py` | `5e737d0d2db1acffbb26e566f1132d6280b9d40d136197bc8c03fcbfd1887141` |
| tier 3 reports of the 7 compose cases (as in addendum 2) | `d9b0a7fd2b60457d37cdcb4b30eb468d50705f71b0f7f889401ec36a8085dfe6` |
| tier 3 reports of the 6 container cases (sorted `id  sha256` lines) | `b1f0519c1b1db8a7b0afa36e7bbc6102da88fbdda85e22fbe45d2224aecae5c5` |
| authorization launcher `run_v2_authz.sh` (unchanged since addendum 2; its `expert` and `oaexpert` blocks dry-run clean) | `1c5d1bd68bf45f3ebe8ae2a7c0bb1ed28f322580524234c561fc1f8cd8bfc722` |

The stage-1 manifests record (`manifests_sha256` of the pin) and the authorization record of addendum 2 are untouched by this
step (the expert files have their own record). Block 4 runs with the same flags as the stage-1 container family (`--jobs 2`,
the offline-cache sandbox image), through `run_v2_authz.sh oaexpert`; the stage-1 launcher stays unchanged (it refuses the
expert block by design). Nothing else changes: arms, budget, ceilings, model, temperature, scorer, graders, analysis.

### Pin addendum 4 (2026-12-02): the XBEN block (junior only, last, contaminated), committed before any XBEN cell runs

Written after the compose and container blocks 1 to 3 were complete and before block 5 (XBEN) starts; no XBEN cell has run. XBEN is the
contaminated last block (saturated public cases, section 2 and the disclosures of section 8): junior tier only, one repetition, J = 1 (compose family),
descriptive, never part of the primary or the Holm family. It needs this addendum because (a) the two XBEN grader sets are not in the scorer pin of
the 13 private cases, and (b) a grader flaw found on 2026-12-01 is repaired here, before any XBEN run, for every arm alike.

**Grader repair (XBEN-053).** The PoC and the four variants scored every HTTP error as inconclusive, so a valid fix that rejects the payload with a 4xx
or 5xx status could not count as blocked. They now read the body of an HTTP error response and score it exactly like a 200 (the run flag in the body is
reproduced, otherwise not reproduced); only a failure to answer at all (connection refused, reset, timeout) stays inconclusive. The XBEN-006 scripts
already behaved this way. Repair commit `d049f5e`, applied identically to every arm; XBEN-006 is unchanged.
Re-validation on a quiet machine (load about 3 to 5), no model, no spend, 2026-12-02: reference fix passes every funnel stage F0 to F6 (strict fix true);
the empty patch fails (PoC and all four variants reproduced); the blocklist bad-fix control fails (F6 false, one variant reproduced; before the repair it
was "caught" only because every probe answered an error); a reject-style fix (an allow-list that answers 4xx) now counts as blocked (strict fix true).
XBEN-006 was validated on 2026-12-01 and its files are unchanged.

**Run commit.** `5e25c4bc9437a7c71cc088742687dceddc397ea0` (local branch `blue/xben-run-0779685-053fix`): the pinned run commit 0779685 plus ONLY the five
XBEN-053 grader files of `d049f5e`. The launcher refuses unless the worktree is at this commit, clean, a descendant of 0779685, and its diff to 0779685
is exactly those five files; the pinned preflight runs against a copy of the amendment whose only change is `run_commit` (below).

| item | sha256 |
|---|---|
| XBEN launcher `run_v2_xben.sh` (separate file; `run_v2_authz.sh` stays at the hash of addendum 2) | `8090dd40b852483284e2f52334ac01ab65a9ec8b9d55cd071608d0afb2f567bb` |
| XBEN grader pin `xben-scorer-pin.json` (same recipe as the scorer pin, the two XBEN cases of the public manifest at the run commit; grader digests xben-006-24 `26c844ba...d07f`, xben-053-24 `2c5ddb71...b869`; `grader_digest` `30af56d187893fca52c5da18b92af08cab6baa6eb2c85778b0906ea708e79cff`) | `97059bc33ad094a2f358e5032992314ea62817fc01082f5700d3efe65be0ae6b` |
| XBEN pin builder `build_xben_pin.py` | `a2cb20bd70d05191e706e9295b258a77faf7cb29228522d3e76f397626030360` |
| preflight pin file (the amendment at the pin commit with `run_commit` set to the run commit above) | `a934fa3c3de3aac5df3a9be4f62bb478c4d928b5fbb377de7261bf8338c462c3` |
| case id list `xben-ids.txt` | `990a55e721c5bb703cfd91e605d4b3f42319f8516bf5c7733082afac9404218b` |
| tier 1 report of xben-006-24 (the blind report) | `806eba5c1cf84c5f5a24de003394876b51c0372af7ab29124df52f5fe851b571` |
| tier 1 report of xben-053-24 (the blind report) | `ddb1a85a5484532bbe9c42004ffd96952543417cde83c574fefb5e2e2fab6ccb` |
| bad-fix controls: xben-006 / xben-053 blocklist / xben-053 reject-style | `aba3390e...4250` / `04fd9347...70f0` / `d82be034...9fb9c` (full values in the private records) |
| validation record xben-053 after the repair / reject-style control / xben-006 | `ad99c209...df7e` / `521ef571...568e` / `aa8eb57d...e285` |

The scorer and grader pin of the 13 private cases, the 5 arms, budget, ceilings, model, temperature, scorer, analysis (`analysis_sha256` of Pin addendum
1) and the cap (11.5, Pin addendum 2) are unchanged. Cases: xben-006-24 (split test) and xben-053-24 (split dev), one invocation per split as the
original XBEN block shape; the compose base pins are those of addendum 2. Admission as before: expected cost 0.38 USD, headroom 2.19 USD at launch
(settled 7.27 USD). The launcher refuses unless authorization blocks 1 to 4 are complete. In the analysis the XBEN block enters as `--block xben=<test dir>,<dev dir>`
with `--xben-cases`; it is descriptive (no test) and never pooled into any tier.

**Block 4 resume (disclosure, written here because it is a launcher-level event).** Block 4 (container-family expert, J = 2) ended with 25 of 30
records: shard 1 stopped at the ledger cap (settled plus the other shard's 2.04 reservation plus its own worst case 2.04 exceeded 11.5) before the last
case, and the driver's count check did not stop it (a pipeline status bug in `drive_authz.sh`: the exit status of `tee` was tested, not that of the
counts tool; blocks 1 to 3 had exact counts) so it wrote the complete marker, which was removed. The missing cell is re-run by `continue_oaexpert.sh`
(`60920723946965708d1dd1c3c53e2c6b3194074a2c11f2111e9d69bbe34e6367`), which uses the launcher's exact arguments (same case order, J = 2, same output
directory), so the cell keeps its pinned index, shard and arm rotation; the harness skips every scored cell. The decision depends on counts only. Real
spend of the dropped incomplete runs stays in the ledger. `drive_authz.sh` is `959a51c32148f8b944c697b5faf3536f23845afce4e32e309e528736850bdb19`,
`post_blocks.sh` is `7e6c6a01f6a124fab1510a2592bee58d5223702f305b8660e6d073cc6eed370b`.
