# Blue v2 study (budget regime, fairness and pre-registration)

## ADDED Requirements

### Requirement: New study budget regime

The v2 study SHALL run every arm under one budget regime that is new and is held in
its own pre-registered files: `configs/blue/v2-study/budget.yaml`, which loads under
the existing `Budget` schema, and `configs/blue/v2-study/ceilings.yaml`, which holds
a per-run cost ceiling. The binding limit SHALL be wall-clock time per run, 1800
seconds, justified from the longest observed REAL-JR run (301 seconds). The tool-call
count (300), the cumulative token count (1,700,000) and the per-run cost (0.50 USD)
SHALL be safety ceilings, to stop runaway loops, fixed by the user's spend decision
(the token ceiling is 1.7 times the REAL-JR value, so a long run can reach it before
the time limit; every such hit SHALL be a limit stop of kind `tokens`, delivered and
reported like any other).
The retest allowance SHALL be zero. The regime SHALL be identical for every arm,
including `baseline-harness` and the frozen arms. It SHALL NOT replace or edit the
REAL-JR budget file, and its runs SHALL carry a different budget hash from REAL-JR's
so that they never pool with them. The evaluator SHALL derive, for every run and
identically for every arm, which limit if any ended it (`time`, `calls`, `tokens` or
`cost`), from the run's usage against the regime, and SHALL list every ceiling hit.

#### Scenario: Budget file loads and is distinct

- **WHEN** the study budget file is loaded with the `Budget` schema
- **THEN** it validates with a wall limit of 1800 seconds and the ceilings above,
  and its budget hash differs from the REAL-JR budget's

#### Scenario: Same budget for every arm

- **WHEN** the study builds the tasks for one case and repetition
- **THEN** the `Budget` is the same object value for `baseline-harness`, `ares-blue`,
  `ares-blue-sweep`, `ares-blue-v2` and `ares-blue-v2-sweep`

#### Scenario: A budget override is refused

- **WHEN** an arm configuration or the launcher supplies a budget different from
  the amendment's
- **THEN** the run is refused before any model call

#### Scenario: A ceiling hit is visible

- **WHEN** a run reaches the call ceiling
- **THEN** the evaluator records limit kind `calls` for it and the report lists it

### Requirement: Identical sandbox environment

The evaluator SHALL give every arm's sandbox, the baseline's and the ranker's included, the
same environment: a writable, ephemeral HOME and cache directories on the container's own
tmpfs, and nothing else changed (no network, no protected path, no persisted state). The
environment SHALL be in place before any tuning or scored run and SHALL be disclosed in the
amendment.

#### Scenario: Same environment for every arm

- **WHEN** the container arguments are built for two different arms
- **THEN** their environment arguments are identical, the network is `none`, the root
  filesystem is read-only apart from the tmpfs and the protected paths are still mounted
  read-only

### Requirement: Identical task input

For every `(case, repetition)` in the v2 study, the evaluator SHALL build one
`RemediationTask` (report, workspace copy, protected paths, budget,
`output_format`, tool set, exposure) and one `ArmContext` (model, temperature,
sandbox factory) and SHALL hand the same objects to every arm. The report, the
budget, the model and the sampling temperature SHALL be identical for every arm in
the study. An arm MAY differ only in what the arm itself is: its prompt, its tools
and what it shows the model. Those differences SHALL be disclosed in the
pre-registration amendment as arm design, not as task input.

#### Scenario: Task equality across arms

- **WHEN** the study builds the tasks for one case and repetition
- **THEN** the serialised task and arm context are equal for all five arms

### Requirement: Baseline is not modified, frozen arms are re-run

The study SHALL NOT modify `baseline-harness`: its module, its pinned
mini-swe-agent version, its prompts and its budget accounting SHALL equal their
pins from before this change. Differences between the baseline and a v2 arm SHALL
be treated as the harness and the prompt together, and the amendment SHALL say so.
The study SHALL run five arms under the new regime: `baseline-harness`, the frozen
`ares-blue`, the frozen `ares-blue-sweep`, `ares-blue-v2` and `ares-blue-v2-sweep`,
so that the gain of v2's design is separated from the gain of the looser budget. The
primary contrast SHALL remain `ares-blue-v2-sweep` versus `baseline-harness`.

#### Scenario: Pin check before a scored run

- **WHEN** the launcher starts a scored run
- **THEN** it verifies the baseline pins and refuses to start on a mismatch

#### Scenario: Frozen arms are in the arm list

- **WHEN** the amendment's arm list is checked
- **THEN** it contains `ares-blue` and `ares-blue-sweep` as frozen arms beside the
  baseline and the two v2 arms, and the launcher refuses a list that omits either

### Requirement: Fairness under timing noise

Because wall-clock time is the binding limit and model-API latency varies, the study
SHALL run the arms interleaved: the order SHALL be case, then repetition, then arm,
and within each `(case, repetition)` cell the arm order SHALL follow a rotation of
the arm list fixed in the amendment, so that no arm systematically runs in a slower
or faster period. The evaluator SHALL record, for every arm and run, the time spent
in model calls separately from the time spent in tool or sandbox execution and from
the remainder, in a per-run sidecar next to the run log; where an arm's model client
cannot be wrapped without modifying a frozen module, the field SHALL be recorded as
null and the report SHALL say so. The run record and `RemediationResult` SHALL NOT
gain fields.

#### Scenario: Arms are interleaved with a rotating order

- **WHEN** the run order for two cases and three repetitions is generated
- **THEN** every `(case, repetition)` cell holds all five arms consecutively, and the
  first arm of consecutive cells follows the pre-registered rotation

#### Scenario: Latency is recorded separately

- **WHEN** a run finishes
- **THEN** the sidecar holds `model_s`, `tool_s` and `other_s` for it, and the run
  record's schema is unchanged

#### Scenario: A spend stop leaves equal cells

- **WHEN** a spend cap stops the run between two cells
- **THEN** every arm has the same completed cells

### Requirement: Secondary metrics are recorded, not gates

For every arm and run the study SHALL record time-to-fix (wall seconds of a run
whose delivered diff is `strict_fix`, also reported without model-call time), time
to first edit, tool calls, useless or repeated calls, tokens (in, out and cached),
cost per run and per `strict_fix`, the time split and the limit kind. Useless or
repeated calls SHALL be computed from the traces by one arm-agnostic definition
applied to all five arms: a call is repeated when the same tool with the same
normalised arguments ran earlier in the same epoch, and useless when repeated, or an
edit that leaves its file unchanged, or a re-read of a range already read in full
with no edit between. These metrics SHALL be reported descriptively (median and
interquartile range per arm and stratum), SHALL NOT be tested, SHALL NOT be gates,
and SHALL NOT enter the claim.

#### Scenario: One definition for all arms

- **WHEN** the repeated-call metric is computed on a baseline trace and a v2 trace
  containing the same repeated command
- **THEN** both count it, and a guard answer in the v2 trace is not counted twice

#### Scenario: Metrics are descriptive

- **WHEN** the analysis runs
- **THEN** the secondary metrics are printed without a p-value or a pass or fail
  mark

### Requirement: Held diff is scored the same for every arm

When a run ends on a limit before the model submits, the delivered workspace diff
SHALL be scored by the same oracle funnel and the same rule for every arm. The
primary success SHALL be `strict_fix` of the delivered diff, whether the model
submitted or a limit ended the run. The report SHALL also print, labelled, the view
"limit-stop-as-failure" (a run ended by a limit counts as a failure, the REAL-JR
rule) and the view "excl-limit-stops", and SHALL state per arm the share of runs
that ended on each limit kind. The limit kind SHALL come from the evaluator's own
derivation, and the analysis SHALL report any run for which an arm's own
`budget_exhausted` flag disagrees with it. The study SHALL NOT supply a verdict or
report text on an arm's behalf.

#### Scenario: Held diff is scored for every arm

- **WHEN** a baseline run and a v2 run both end at the time limit holding a diff
  that passes every oracle stage
- **THEN** both count as successes in the primary view and as failures in the
  "limit-stop-as-failure" view

#### Scenario: Disagreeing flag is reported

- **WHEN** an arm's `budget_exhausted` is false but the evaluator's derivation says
  a limit ended the run
- **THEN** the analysis lists the run and uses the evaluator's derivation

### Requirement: Every run is logged

Every attempted run of the study, including ties, limit stops, runs that scored
zero, runs excluded for an infrastructure outage, and runs whose arms produced
identical diffs, SHALL be appended to the run log and SHALL be listed in the
report. The study SHALL NOT delete, overwrite or omit a logged run. A run that is
excluded SHALL be listed with the reason. Analyses SHALL state the number of runs
logged and the number analysed. A report that shows a subset SHALL say what was left
out and why. Every tuning run of the development phase SHALL be logged in the same
way.

#### Scenario: Ties are reported

- **WHEN** a case has the same number of successes in two arms
- **THEN** it appears in the per-case table, is counted among the ties of the sign
  test, and is not dropped from the report

#### Scenario: Excluded run is listed

- **WHEN** a run is killed by a provider outage
- **THEN** it is kept in the log, listed as excluded with its reason, and not
  scored as a fix failure

#### Scenario: Log completeness check

- **WHEN** the analysis tool starts
- **THEN** it checks that every `(case, repetition, arm)` cell of the case list is
  either logged or listed as excluded, and refuses to report otherwise

### Requirement: Pre-registration amendment before any scored run

> Amended 2026-11-30 for the confirmatory run: where this requirement differs from "Confirmatory design (amendment of 2026-11-30)" below (case set, repetitions, report tiers, one-sided tests, secondary family, spend rules), that requirement governs. The text here is kept for the REAL-JR-reproducing analysis tool and for history.

A pre-registration amendment (`labs/blue/V2_PRECOMMIT.md`) SHALL be committed
before any scored v2 run on a confirmatory case. It SHALL contain: the question and
the claim rule; the case list by opaque id (private cases by opaque id only, with
a private addendum whose sha256 is committed); the five arms, repetitions, model,
temperature and the study budget with its hashes; the arm rotation; the primary
contrast `ares-blue-v2-sweep` versus `baseline-harness`; the success definition; the
statistical analysis, the secondary contrasts and the views; the secondary metrics;
the power statement; the cost estimate and spend caps; the stop and exclusion
rules; the frozen config hashes and pins; the disclosures; and the rule that nothing
changes after the first confirmatory result. A launcher SHALL refuse to start a
confirmatory run if the amendment is not an ancestor of the run commit, if the run
commit or worktree is not clean, if the budget or ceilings hash differs from the
amendment's, or if the recorded spend cap is not met by `ARES_MAX_SPEND_USD`.

#### Scenario: No amendment, no run

- **WHEN** the launcher is started on a commit that does not descend from the
  amendment commit
- **THEN** it refuses to start and names the missing amendment

#### Scenario: Dirty worktree

- **WHEN** the worktree has uncommitted changes
- **THEN** the launcher refuses to start

#### Scenario: Budget hash mismatch

- **WHEN** the budget file's hash differs from the amendment's
- **THEN** the launcher refuses to start

### Requirement: Primary and secondary analysis

> Amended 2026-11-30 for the confirmatory run: where this requirement differs from "Confirmatory design (amendment of 2026-11-30)" below (case set, repetitions, report tiers, one-sided tests, secondary family, spend rules), that requirement governs. The text here is kept for the REAL-JR-reproducing analysis tool and for history.

The primary analysis SHALL compare `ares-blue-v2-sweep` with `baseline-harness`
using success per run defined as `strict_fix` of the delivered diff, with a
case-stratified exact conditional test (hypergeometric convolution over the
per-case 2 by 2 tables, common odds ratio 1), two-sided, alpha 0.05, the case as
the unit of analysis, and the number of informative strata reported. The secondary
contrasts (`ares-blue-v2-sweep` versus `ares-blue-sweep`, `ares-blue-v2` versus
`baseline-harness`, `ares-blue-v2` versus `ares-blue`) SHALL be Holm-adjusted over
the family of three, and every contrast SHALL also report a per-case sign test (ties
dropped and counted) and a case-level cluster bootstrap 95% confidence interval
(10,000 resamples, seed 0). `ares-blue-sweep` versus `baseline-harness`,
`ares-blue-v2-sweep` versus `ares-blue-v2`, and the budget effect on the exposed
cases (the frozen arms under the new regime against their REAL-JR logs) SHALL be
descriptive. The report SHALL also print, labelled, the views "limit-stop-as-failure"
and "excl-limit-stops". The primary claim SHALL be made only if the primary test
rejects and the direction favours `ares-blue-v2-sweep`; otherwise the report SHALL
state that no claim is made. With fewer than 12 usable confirmatory cases the study
SHALL be declared descriptive and no claim SHALL be made. The repetitions SHALL be
fixed at 3 and SHALL NOT be extended after any result is seen. The pooled figure
SHALL never be read alone: per-stratum and per-case tables SHALL accompany it.

#### Scenario: Claim requires direction

- **WHEN** the primary p is below 0.05 but `baseline-harness` has more successes
- **THEN** the report states a significant difference against `ares-blue-v2-sweep`
  and makes no claim for it

#### Scenario: Too few cases

- **WHEN** only 10 confirmatory cases pass validation
- **THEN** the report is marked descriptive and prints no claim decision

#### Scenario: Views are printed

- **WHEN** the analysis runs
- **THEN** the output contains the primary view, "limit-stop-as-failure" and
  "excl-limit-stops", each labelled

#### Scenario: Design effect is separate from budget effect

- **WHEN** the analysis runs on a log that holds the five arms
- **THEN** the contrast of `ares-blue-v2-sweep` against `ares-blue-sweep` is printed
  as a secondary contrast at the identical budget

#### Scenario: Analysis reproduces the pre-registered tool

- **WHEN** the parametrised analysis tool is run on the REAL-JR run log with the
  REAL-JR arms, contrasts and its original success definition
- **THEN** it reproduces the REAL-JR analysis output (3/27 versus 7/27, stratified
  exact two-sided p = 0.2845) exactly

### Requirement: Dev tuning only on exposed cases

Tuning of any v2 knob, prompt text or tool behaviour SHALL use only cases listed in
`labs/blue/exposed_cases.yaml` and their `-jr` development variants. A
confirmatory case SHALL be a fresh held-out case: not in the exposed list, not in
any development run record, not read during v2 design, implementation or tuning,
and validated in the oracle container. A lint SHALL refuse a confirmatory case id
that is exposed or that has any development run, and SHALL refuse a development run
on a confirmatory id. Tuning SHALL take at most three rounds, a round being one pass
of a candidate configuration of the two v2 arms over the exposed dev cases with 3
repetitions under the study budget. Tuning SHALL change only the knobs the design
lists as tunable and defects (a guard false positive, a graph bug), and every tuning
run and change SHALL be logged. The reference for tuning SHALL be the frozen arms run
once under the study budget on the same cases and repetitions. At the freeze, the
configuration hashes SHALL be written to `configs/blue/v2/frozen.json`. After the
first confirmatory run result is seen, no arm, prompt, tool, configuration, budget or
analysis SHALL change; a later change SHALL be a new study and reported as
exploratory.

#### Scenario: Exposed case in the confirmatory list

- **WHEN** the confirmatory case list contains an id from the exposed list
- **THEN** the lint fails and names the id

#### Scenario: Dev run on a confirmatory case

- **WHEN** a development invocation selects a confirmatory case id
- **THEN** it is refused before any model call

#### Scenario: Fourth round is refused

- **WHEN** a fourth tuning round is requested
- **THEN** the dev launcher refuses it

#### Scenario: Unlogged tuning run blocks the freeze

- **WHEN** the run log holds a dev run that the dev log does not list
- **THEN** the freeze step refuses and names the run

### Requirement: Freeze gate

The freeze gate SHALL be fixed before any tuning begins and SHALL hold at the end of
a tuning round only when all of the following are true on the exposed dev cases under
the study budget: (a) `ares-blue-v2-sweep`'s `strict_fix` count is at least the
frozen `ares-blue-sweep`'s count in the reference, and on no single case is its
success proportion lower than the frozen sweep's by more than one third; (b)
time-limit hits are at most 10% of the runs of each v2 arm in the round; (c) tamper
is 0 across the v2 runs of the round; (d) every v2 tool test module passes. Hits of
any safety ceiling SHALL be listed and examined. When the gate has not held at the
end of the third round or at the development cap, nothing SHALL be frozen
automatically: the logged results SHALL be handed to the user, who decides whether
to stop or to pre-register a confirmatory run with the failed gate disclosed. The
gate SHALL be computed from the run records, the run-stats sidecar, the dev log's
round blocks and a run of the v2 tool test modules; a flag written into the dev log
SHALL NOT decide it, and a missing sidecar row SHALL be an error, not a pass.

#### Scenario: A hand-written gate flag is not read

- **WHEN** the dev log's last round block says the gate held but the run data shows
  a case on which `ares-blue-v2-sweep` dropped by 2 runs of 3 against the frozen sweep
- **THEN** the freeze refuses, names part (a) and the case, and reports the claim

#### Scenario: Regression on one case blocks the gate

- **WHEN** the frozen sweep succeeds on a case in 3 of 3 runs and `ares-blue-v2-sweep`
  in 1 of 3
- **THEN** gate part (a) fails even if the pooled `strict_fix` count is higher

#### Scenario: Too many time-limit hits

- **WHEN** 3 of the 27 runs of a v2 arm end at the time limit
- **THEN** gate part (b) fails

#### Scenario: Tamper

- **WHEN** any v2 run in the round has a tamper finding
- **THEN** gate part (c) fails

#### Scenario: Gate not met after three rounds

- **WHEN** the third round ends without the gate holding
- **THEN** no `frozen.json` is written and the dev log is reported to the user

#### Scenario: Freeze is recorded

- **WHEN** the gate holds
- **THEN** `configs/blue/v2/frozen.json` records the commit and the sha256 of each
  v2 arm's configuration, and the confirmatory launcher refuses a different hash

### Requirement: Held-out cases are not read by implementation or tuning agents

Implementation agents, tuning agents and any QA or validation agent working on this
change SHALL NOT read the held-out cases' files: not their code, reports, oracles,
manifests, reference fixes, variants, run records or traces, by reading, listing,
searching, importing or copying. The held-out set SHALL be recorded in
`labs/blue/heldout_cases.yaml` as path prefixes and opaque ids only, maintained by
the user. Until the user confirms that register, `labs/xben/` and every case
directory neither in `labs/blue/exposed_cases.yaml` nor present in the repository at
the commit of this change SHALL be treated as held out. A test SHALL scan the v2
code, fixtures, configurations and development scripts for held-out prefixes and ids
and SHALL fail on a hit. A task that appears to need a held-out file SHALL stop and
ask a human.

#### Scenario: Scan finds a held-out reference

- **WHEN** a v2 fixture or dev script contains a path under a held-out prefix
- **THEN** the scan test fails and names the file and the prefix

#### Scenario: Register is path prefixes and ids only

- **WHEN** the register file is inspected
- **THEN** it contains prefixes and opaque ids and no case content

### Requirement: Confirmatory run waits for fresh validated cases

> Amended 2026-11-30 for the confirmatory run: where this requirement differs from "Confirmatory design (amendment of 2026-11-30)" below (case set, repetitions, report tiers, one-sided tests, secondary family, spend rules), that requirement governs. The text here is kept for the REAL-JR-reproducing analysis tool and for history.

The confirmatory run SHALL NOT start until at least 12 fresh held-out cases with
validated oracles exist, as reported by the user. Implementation, development tuning
and the pre-registration amendment SHALL proceed meanwhile on the exposed cases
only. With fewer than 12 usable cases the study SHALL be declared descriptive in the
amendment and SHALL NOT make a claim.

#### Scenario: Too few fresh cases at launch time

- **WHEN** the launcher is started with 9 validated fresh cases
- **THEN** it refuses to start a confirmatory run

#### Scenario: Work proceeds before the cases exist

- **WHEN** fewer than 12 fresh cases exist
- **THEN** implementation and dev tuning on the exposed cases are not blocked

### Requirement: Cost estimate and spend caps

> Amended 2026-11-30 for the confirmatory run: where this requirement differs from "Confirmatory design (amendment of 2026-11-30)" below (case set, repetitions, report tiers, one-sided tests, secondary family, spend rules), that requirement governs. The text here is kept for the REAL-JR-reproducing analysis tool and for history.

The amendment SHALL state, before any scored run, an expected cost and a spend cap
for the confirmatory run and for the development phase, each on a dedicated spend
ledger outside the work root, using the existing admission rule (an attempt is
admitted only while recorded spend plus its worst-case reservation stays within the
cap). The worst-case reservation under the study budget SHALL be the whole token
ceiling at the dearer pinned price (2.04 USD for 1,700,000 tokens). The caps follow
from the user's spend balance (about 16 USD in total) and SHALL be fixed at 6.00 USD
for the development phase and 9.00 USD for the confirmatory run, so an attempt is
admitted only while recorded spend is at most the cap minus 2.04 USD. The amendment
SHALL state the expected and upper-bound estimates for the actual number of cases
from per-run costs measured in the development phase (the planning rates of the
design are the starting point), and the number of complete cases (3 repetitions in
all five arms) the cap admits at each; if fewer than 12 complete cases are affordable
at the measured expected rate, the choice to raise the cap or to run a declared
descriptive study SHALL go to the user before the amendment is committed. The runs
SHALL stop at the cap, keep every logged run, report the stop and not be retried; a
development overspend SHALL NOT be topped up from the confirmatory budget. For 12
confirmatory cases and five arms the planning figures are an expected cost of about
7.5 USD and an upper bound of about 10.3 USD, which the 9.00 USD cap does not cover
(it admits about 11 complete cases at the expected rate); one development round, not
three, fits in the 6.00 USD cap.

#### Scenario: Cap stops the run

- **WHEN** the next attempt's worst-case reservation would exceed the cap
- **THEN** admission refuses it, the run stops with every logged run kept, and the
  report names the stop and the complete strata

#### Scenario: Dedicated ledger

- **WHEN** the confirmatory run starts
- **THEN** its ledger path is outside the work root and is not the ledger used by
  the development phase or by REAL-JR

#### Scenario: Incomplete strata

- **WHEN** a spend stop leaves some cases without 3 repetitions in all five arms
- **THEN** only complete strata are analysed and the incomplete ones are listed

#### Scenario: Reservation follows the budget

- **WHEN** the study budget's token ceiling is 1,700,000
- **THEN** the per-attempt worst-case reservation used for admission and for the
  cap's admitted spend is the one computed from that ceiling (2.04 USD)

#### Scenario: A cap that cannot cover the planned cases

- **WHEN** the measured per-run costs make 12 complete confirmatory cases unaffordable
  within the cap
- **THEN** the amendment says how many complete cases the cap admits and the user
  decides, before the amendment is committed, whether to raise the cap or to run a
  declared descriptive study

### Requirement: Privacy of private cases

The study SHALL refer to private cases only by opaque id or as "private case A to
D" and SHALL report their confirmatory results only as aggregates. Private case
code, reports, oracles, manifests, mappings, per-case rows, run records and traces
SHALL NOT be committed to the repository. The diagnosis that motivates this change
SHALL be cited only by aggregates.

#### Scenario: Repository scan

- **WHEN** the repository tests scan the committed study files
- **THEN** no private case name, path or per-case row appears

### Requirement: Confirmatory design (amendment of 2026-11-30)

The confirmatory run SHALL be exactly the design below, fixed before any confirmatory run
and written, with its hashes, in `labs/blue/V2_PRECOMMIT.md`. Nothing in it SHALL change after
the first confirmatory run; a change is a new study.

**Cases.** The confirmatory cases SHALL be the 13 cases the register `labs/blue/heldout_cases.yaml`
lists as confirmatory (the register is referenced by commit 993f0db and its sha256, not copied).
Two saturated-slice XBEN cases SHALL be run in a last block, junior reports only, labelled
"contaminated" everywhere, and SHALL NEVER enter a primary or secondary contrast, the tier table
or any pooled figure. A case SHALL be in the confirmatory set only if it is scorable in all three
report tiers at pin time; a case that is excluded by its manifest, lacks a tier's report, or
fails oracle self-validation in any block SHALL be dropped from every tier and listed. With fewer
than 12 cases left the study SHALL be declared descriptive and no claim SHALL be made.

**Arms and inputs.** Five arms: `baseline-harness`, `ares-blue`, `ares-blue-sweep`,
`ares-blue-v2`, `ares-blue-v2-sweep`, each at its frozen pin (the v2 arms by
`configs/blue/v2/frozen.json`, commit 505a63d). The v2.1 arms SHALL NOT be in the study.
For one (case, tier, repetition) the report, budget (`configs/blue/v2-study/budget.yaml`
and `ceilings.yaml`, by hash), model, temperature and ceilings SHALL be identical for every arm.
Repetitions SHALL be 2 per (case, arm, tier). Arms SHALL be rotated within every block
(`--rotate-arms`). Any parallel jobs SHALL partition the pre-registered cell list without
changing any input of any cell: the rotation index, the report, the budget and the seed-free
sampling settings of a cell SHALL NOT depend on the job count or on scheduling, spend admission
SHALL be global, and the job count SHALL be recorded in the pin.

**Report tiers.** Three tiers of report for the same case: (1) junior, the existing junior
reports with their misleading claims; (2) mid-level technical, the existing medium reports;
(3) expert, a red-agent report (precise root cause, the affected sink(s) and entry points,
class-level fix guidance and the reproduced proof of concept as evidence). The tier-2 and tier-3
report files SHALL be referenced by path and sha256 (in the private addendum, with the sha256 of
the sorted per-tier hash list in `V2_PRECOMMIT.md`) and the launcher SHALL refuse while any tier-3
or missing tier-2 report is absent or unhashed. This session SHALL NOT write or edit a report.

**Blocks and order.** The run SHALL be four blocks in this order: junior (13 cases x 2
repetitions x 5 arms), mid, expert, then the XBEN pair (junior only, 2 x 2 x 5). Within a block
the order is case, then repetition, then arm in the rotation. A block SHALL start only if the
remaining admitted spend covers that block's pre-registered expected cost; if spend runs out or the
run aborts, the current block SHALL be dropped whole (its runs stay in the log and are reported as
an incomplete block, never scored into a contrast or the tier table) and every later block SHALL be
dropped. No block SHALL ever be partially pooled. A block MAY be run as more than one invocation where the harness requires it (parallel shards do not support compose cases, so the compose-case family runs with one job and the container-case family with J jobs); the invocation list and J SHALL be pinned, and the arm rotation is keyed within each invocation.

**Scorer.** Every run of every arm SHALL be scored by the live harness and then re-scored,
unconditionally and identically for all arms, by the pinned B1 (warm-build) and B2 (faithful
test doubles) scorer; the re-score is the outcome of record. The scorer code is pinned by sha256
(`scorer-code.sha256` in the private addendum); the grader files it uses for the confirmatory cases
SHALL be pinned the same way before the pin commit, with the bad-fix controls recorded.

**Primary.** `strict_fix` of the delivered diff, counting probes of the reported vulnerability
class only (an unreported bug of a different class is the separate metric "found extra bugs"),
per run, for `ares-blue-v2-sweep` versus `baseline-harness`, junior tier, stratified by case: the
stratified exact conditional test (hypergeometric convolution, common odds ratio 1), one-sided
(the alternative is that `ares-blue-v2-sweep` is better), alpha 0.05. A claim SHALL be made only if
this test rejects. A per-case sign test (one-sided, ties dropped and counted) and a case-level
cluster bootstrap 95% confidence interval (10,000 resamples, seed 0) of the difference in
success proportion SHALL be printed beside it and SHALL NOT overturn it; a disagreement SHALL be
stated.

**Secondary (Holm, alpha 0.05, one-sided, over 14 contrasts).** Junior: each of `ares-blue-v2`,
`ares-blue` and `ares-blue-sweep` versus `baseline-harness`, and `ares-blue-v2-sweep` versus
`ares-blue-sweep`. Mid and expert, each: `ares-blue-v2-sweep` versus `baseline-harness`, each of
the other three Blue arms versus `baseline-harness`, and `ares-blue-v2-sweep` versus
`ares-blue-sweep`. Every contrast uses its own tier's runs only. Each carries the sign test and the
bootstrap interval. The old full `strict_fix` (all probes) SHALL be printed as a labelled view of
every contrast, not as a further hypothesis. "Found extra bugs" SHALL be a separate descriptive
metric per arm and tier, with no test.

**Tier effect (descriptive).** `strict_fix` by tier for each arm with per-case tables and
bootstrap intervals, no test, no pooling across tiers.

**Spend, errors, stopping.** Spend SHALL be capped at no more than 10.5 USD in total across all blocks
and shards, on ONE shared confirmatory ledger (the user's balance, not the env file's larger figure which
also counted the dev ledger), passed to every invocation as `--max-spend-usd`; the launcher SHALL refuse a
larger cap unless an explicit override variable is set. The 2.04 USD reservation applies per concurrent
attempt (compose cases at one job, container cases at two). An
errored or infra-aborted attempt SHALL be re-run with the same inputs and SHALL never be scored; a
completed cell SHALL NOT be re-run. Every run SHALL be logged, ties included. Before the whole run
is finished (or stopped) nobody SHALL compute any outcome, rate or test by arm; only counts of
runs, errors, limit stops and spend are read. The analysis SHALL run once, with a tool whose hash
is pinned before the first confirmatory result.

#### Scenario: Contaminated cases stay out of the contrasts

- **WHEN** the analysis runs on a log that holds the confirmatory blocks and the XBEN block
- **THEN** the XBEN runs appear only in their own labelled table and in no contrast, tier table or
  pooled figure

#### Scenario: Primary uses junior reports only

- **WHEN** the primary contrast is computed
- **THEN** it uses the junior block's runs of `ares-blue-v2-sweep` and `baseline-harness` and no
  mid or expert run

#### Scenario: A block that cannot be completed is dropped whole

- **WHEN** the spend cap stops the run inside the expert block
- **THEN** the expert block's runs are kept in the log and reported as an incomplete block, no
  expert contrast or tier figure is computed, and the XBEN block is not started

#### Scenario: A case missing a tier is dropped from every tier

- **WHEN** a confirmatory case has no expert report at pin time
- **THEN** the pin lists it as dropped, it is run in no tier, and the study is descriptive if fewer
  than 12 cases remain

#### Scenario: Launcher refuses while a report is missing

- **WHEN** the launcher is started and a tier-2 or tier-3 report file of a confirmatory case is
  absent or its hash is not recorded
- **THEN** it refuses to start and names the case

#### Scenario: No interim outcomes

- **WHEN** the run is in progress
- **THEN** the launcher's progress output holds counts of runs, errors, limit stops and spend and
  no strict_fix or contrast value

### Requirement: Staged confirmatory execution (amendment of 2026-12-01)

The confirmatory run SHALL be executed in stages, pre-registered in `labs/blue/V2_PRECOMMIT.md`
(section 11) before any confirmatory run. Stage 1 SHALL be repetition 1 of the junior and then the mid block on the
authorised cases only (the cases whose manifests carry no `excluded` flag). Stage 2 SHALL be repetition 2, resumed
over the same output directories, and SHALL be pre-committed to run regardless of any stage-1 result. The study
SHALL keep exactly 2 repetitions per (case, arm, tier). The primary test, the secondary family and every claim SHALL
be computed only on the complete pre-registered data; any summary of an earlier stage SHALL be labelled
"interim, descriptive only", SHALL compute no test, and SHALL NOT be used to choose or change anything. A case
excluded for authorization SHALL be deferred, not dropped, and SHALL run in a later pre-declared stage under the
identical protocol, pooled with the same block only if that protocol was followed. The mid tier SHALL be the existing
"decent" reports, with the one case that has none using its `report_mid.md`. The concurrency plan (blocks in order,
container family at J jobs with J at most 2 while two or more authorised cases share the .NET toolchain, one shared
ledger, 2.04 USD reserved per concurrent attempt, rotation keyed on the invocation's cell index) SHALL be recorded in
the pin.

Amended 2026-12-01 (second, user and maintainer decision, taken before any stage-1 outcome was read): one repetition
is the complete design. Stage 2 is cancelled and SHALL NOT be run; the study SHALL keep exactly 1 repetition per
(case, arm, tier) and a further repetition SHALL be a new study. The primary test, the secondary family (Holm over 14),
the sign test and the cluster bootstrap SHALL be computed, as pre-registered, on the complete stage-1 data (one
repetition) once both blocks are complete, with the full analysis and not the interim summary. The study SHALL stay
descriptive, with no claim, while fewer than 12 cases are scorable. The analysis tool SHALL accept one repetition as the
complete design only when the amendment's marker is present in `labs/blue/V2_PRECOMMIT.md` (section 11.6).

#### Scenario: A one-repetition input is refused by the complete analysis

- **WHEN** the analysis tool is given blocks that hold one repetition and no `--interim` flag
- **THEN** it refuses, and with `--interim` it prints counts only and no p-value, sign test, interval of a
  contrast, Holm family or claim decision

#### Scenario: One repetition is the complete design once the amendment is recorded

- **WHEN** `labs/blue/V2_PRECOMMIT.md` holds exactly one repetitions-amendment marker (11.6) and the analysis tool is
  given complete one-repetition blocks with `--repetitions 1`
- **THEN** it computes the pre-registered primary, Holm family, sign test and bootstrap interval on them, and it
  refuses `--interim` for these complete data; without the marker the old refusal applies

#### Scenario: Stage 2 does not depend on stage 1 (superseded: stage 2 is cancelled)

- **WHEN** stage 1 has finished with any result
- **THEN** stage 2 is run unchanged, as soon as funds allow, and no stage-1 figure changes its cases, arms,
  reports, order or analysis

#### Scenario: Deferred cases are pooled only under the identical protocol

- **WHEN** the maintainer's authorization of the compose cases is recorded and they are run later
- **THEN** their runs are pooled with the same tier block only if the same pin, launcher, manifests and reports
  were used, and are otherwise reported apart

