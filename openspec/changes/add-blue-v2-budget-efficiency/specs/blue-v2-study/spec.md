# Blue v2 study (fairness and pre-registration)

## ADDED Requirements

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
- **THEN** the serialised task and arm context are equal for `baseline-harness`,
  `ares-blue`, `ares-blue-v2` and `ares-blue-v2-sweep`

#### Scenario: A budget override is refused

- **WHEN** a v2 arm configuration or the launcher supplies a budget different from
  the amendment's
- **THEN** the run is refused before any model call

### Requirement: Baseline is not modified

The study SHALL NOT modify `baseline-harness`: its module, its pinned
mini-swe-agent version, its prompts and its budget accounting SHALL equal their
pins from before this change. Differences between the baseline and a v2 arm SHALL
be treated as the harness and the prompt together, and the amendment SHALL say so.

#### Scenario: Pin check before a scored run

- **WHEN** the launcher starts a scored run
- **THEN** it verifies the baseline pins and refuses to start on a mismatch

### Requirement: Every run is logged

Every attempted run of the study, including ties, budget stops, harness-fallback
submissions, runs that scored zero, runs excluded for an infrastructure outage, and
runs whose arms produced identical diffs, SHALL be appended to the run log and SHALL
be listed in the report. The study SHALL NOT delete, overwrite or omit a logged run.
A run that is excluded SHALL be listed with the reason. Analyses SHALL state the
number of runs logged and the number analysed. A report that shows a subset SHALL
say what was left out and why.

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

A pre-registration amendment (`labs/blue/V2_PRECOMMIT.md`) SHALL be committed
before any scored v2 run on a confirmatory case. It SHALL contain: the question and
the claim rule; the case list by opaque id (private cases by opaque id only, with
a private addendum whose sha256 is committed); the arms, repetitions, model,
temperature and budget; the primary contrast `ares-blue-v2-sweep` versus
`baseline-harness`; the success definition; the statistical analysis and the
secondary contrasts and views; the power statement; the cost estimate and spend
caps; the stop and exclusion rules; the frozen config hashes and pins; the
disclosures; and the rule that nothing changes after the first confirmatory
result. A launcher SHALL refuse to start a confirmatory run if the amendment is not
an ancestor of the run commit, if the run commit or worktree is not clean, or if
the recorded spend cap is not met by `ARES_MAX_SPEND_USD`.

#### Scenario: No amendment, no run

- **WHEN** the launcher is started on a commit that does not descend from the
  amendment commit
- **THEN** it refuses to start and names the missing amendment

#### Scenario: Dirty worktree

- **WHEN** the worktree has uncommitted changes
- **THEN** the launcher refuses to start

### Requirement: Primary and secondary analysis

The primary analysis SHALL compare `ares-blue-v2-sweep` with `baseline-harness`
using success per run defined as `strict_fix` AND not `budget_exhausted`, with a
case-stratified exact conditional test (hypergeometric convolution over the
per-case 2 by 2 tables, common odds ratio 1), two-sided, alpha 0.05, the case as
the unit of analysis, and the number of informative strata reported. The secondary
contrasts (`ares-blue-v2` versus `baseline-harness`, `ares-blue-v2` versus
`ares-blue`) SHALL be Holm-adjusted over the family of two, and every contrast
SHALL also report a per-case sign test (ties dropped and counted) and a case-level
cluster bootstrap 95% confidence interval (10,000 resamples, seed 0). The report
SHALL also print, labelled, a view "as scored" (`strict_fix` regardless of a stop),
a view "excl-stops", and a view "reserve-as-stop" in which a run that entered
closing mode counts as a budget stop. The primary claim SHALL be made only if the
primary test rejects and the direction favours `ares-blue-v2-sweep`; otherwise the
report SHALL state that no claim is made. With fewer than 12 usable confirmatory
cases the study SHALL be declared descriptive and no claim SHALL be made. The
repetitions SHALL be fixed at 3 and SHALL NOT be extended after any result is seen.
The pooled figure SHALL never be read alone: per-stratum and per-case tables SHALL
accompany it.

#### Scenario: Claim requires direction

- **WHEN** the primary p is below 0.05 but `baseline-harness` has more successes
- **THEN** the report states a significant difference against `ares-blue-v2-sweep`
  and makes no claim for it

#### Scenario: Too few cases

- **WHEN** only 10 confirmatory cases pass self-validation
- **THEN** the report is marked descriptive and prints no claim decision

#### Scenario: Reserve view is printed

- **WHEN** the analysis runs
- **THEN** the output contains the primary view, "as scored", "excl-stops" and
  "reserve-as-stop", each labelled

#### Scenario: Analysis reproduces the pre-registered tool

- **WHEN** the parametrised analysis tool is run on the REAL-JR run log with the
  REAL-JR arms and contrasts
- **THEN** it reproduces the REAL-JR analysis output (3/27 versus 7/27, stratified
  exact two-sided p = 0.2845) exactly

### Requirement: Dev tuning only on exposed cases

Tuning of any v2 knob, prompt text or tool behaviour SHALL use only cases listed in
`labs/blue/exposed_cases.yaml` and their `-jr` development variants. A
confirmatory case SHALL be a fresh held-out case: not in the exposed list, not in
any development run record, not read during v2 design or tuning, and self-validated
3 of 3 times in the oracle container. A lint SHALL refuse a confirmatory case id
that is exposed or that has any development run, and SHALL refuse a development run
on a confirmatory id. Tuning SHALL stop at the first of: the freeze gate holding,
three development rounds, or the development spend cap. The freeze gate SHALL be
stated in terms of efficiency mechanics (budget-stop rate, calls per run, tamper
and scope-violation counts), never the observed success rate. At the freeze, the
configuration hashes SHALL be written to `configs/blue/v2/frozen.json`. After the
first confirmatory run result is seen, no arm, prompt, tool, configuration or
analysis SHALL change; a later change SHALL be a new study and reported as
exploratory.

#### Scenario: Exposed case in the confirmatory list

- **WHEN** the confirmatory case list contains an id from the exposed list
- **THEN** the lint fails and names the id

#### Scenario: Dev run on a confirmatory case

- **WHEN** a development invocation selects a confirmatory case id
- **THEN** it is refused before any model call

#### Scenario: Freeze is recorded

- **WHEN** tuning ends
- **THEN** `configs/blue/v2/frozen.json` records the commit and the sha256 of each
  v2 arm's configuration, and the confirmatory launcher refuses a different hash

### Requirement: Cost estimate and spend caps

The amendment SHALL state, before any scored run, an expected cost and a spend cap
for the confirmatory run and for the development phase, each on a dedicated spend
ledger outside the work root, using the existing admission rule (an attempt is
admitted only while recorded spend plus its worst-case reservation stays within
the cap). The confirmatory cap SHALL be computed as 1.15 times the upper-bound
estimate plus the 1.20 USD worst-case reservation, rounded up to 0.5 USD; the
estimate SHALL use the measured per-run costs of the earlier study. The
development cap SHALL be fixed at 7.0 USD. The runs SHALL stop at the cap, keep
every logged run, report the stop and not be retried; a development overspend SHALL
NOT be topped up from the confirmatory budget. For 12 confirmatory cases the
planning figures are an expected cost of about 3.3 USD, an upper bound of about 4.0
USD and a cap of 6.0 USD.

#### Scenario: Cap stops the run

- **WHEN** the next attempt's worst-case reservation would exceed the cap
- **THEN** admission refuses it, the run stops with every logged run kept, and the
  report names the stop and the complete strata

#### Scenario: Dedicated ledger

- **WHEN** the confirmatory run starts
- **THEN** its ledger path is outside the work root and is not the ledger used by
  the development phase or by REAL-JR

#### Scenario: Incomplete strata

- **WHEN** a spend stop leaves some cases without 3 repetitions in all four arms
- **THEN** only complete strata are analysed and the incomplete ones are listed

### Requirement: Privacy of private cases

The study SHALL refer to private cases only by opaque id or as "private case A to
D" and SHALL report their confirmatory results only as aggregates. Private case
code, reports, oracles, manifests, mappings, per-case rows, run records and traces
SHALL NOT be committed to the repository. The diagnosis that motivates this change
SHALL be cited only by aggregates.

#### Scenario: Repository scan

- **WHEN** the repository tests scan the committed study files
- **THEN** no private case name, path or per-case row appears
