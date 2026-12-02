# Spec Delta

## Purpose

The v2 Red engine: a planner that turns graph evidence into grounded investigation intents, and
a worker that carries out one intent at a time against the authorized target, recording evidence
and submitting findings to the independent confirmer.

## ADDED Requirements

### Requirement: Only the planner creates intents, and they must be grounded
An intent SHALL be created only by the planner with explicit `parent_ids`. Each parent SHALL be
a fact that is observed or `origin` and not dismissed, or a confirmed finding, from the same
run. Creation SHALL be refused, with a reason and no partial writes, when any requirement fails.
A summary SHALL never be accepted as a parent.

#### Scenario: Grounded intent created
- **WHEN** the planner adds an intent whose parent is the run's origin fact
- **THEN** an `open` intent exists with a `derived_from` edge from the origin fact

#### Scenario: Inferred-only or summary parent refused
- **WHEN** the planner names only an inferred fact or a summary node as a parent
- **THEN** no intent is created and the planner is told why

#### Scenario: Multi-parent intent
- **WHEN** the planner names two verified facts from different branches as parents
- **THEN** the intent has a `derived_from` edge from each of them

### Requirement: Atomic claim and terminal causes
A worker SHALL start an intent only through a conditional `open` → `running` claim that succeeds
at most once. The intent SHALL end as `done` when the worker finishes, `exhausted` when its turn
budget runs out, `blocked` on an infrastructure or model error, or `stopped` when the run ends.
An infrastructure failure SHALL NOT record a fact.

#### Scenario: Double claim
- **WHEN** an intent is claimed twice
- **THEN** the first claim succeeds and the second fails

#### Scenario: Model error blocks without a negative fact
- **WHEN** the worker's model call raises an error
- **THEN** the intent is `blocked` and no fact is produced by it

### Requirement: Worker runs many actions under one intent
A worker SHALL run any number of target actions under the single intent it claimed, without
creating intents. Each action SHALL be stored as an action record with the run, intent, sequence
number, tool, redacted summary and status.

#### Scenario: Several requests, one intent
- **WHEN** a worker makes three HTTP requests while running one intent
- **THEN** three action records exist for that intent with sequences 1, 2 and 3

### Requirement: Worker facts are produced by the intent and observed facts quote evidence
`record_fact` SHALL create a fact with a `produces` edge from the running intent. A fact marked
`observed` SHALL be accepted only when its evidence appears verbatim, after whitespace
normalisation, in an output this intent actually recorded. Otherwise it SHALL be refused with a
reason. Evidence SHALL be redacted before storage.

#### Scenario: Observed fact quoting real output
- **WHEN** the worker records an observed fact whose evidence is a line from its own HTTP response
- **THEN** the fact is stored and produced by the intent

#### Scenario: Unsupported observed claim refused
- **WHEN** the worker records an observed fact whose evidence never appeared in its outputs
- **THEN** no fact is stored and the worker is told to quote verbatim or mark it inferred

### Requirement: Findings go through the unchanged confirmer
`emit_finding` SHALL build the replayable proof and obtain its verdict from the existing
independent confirmer. The resulting finding SHALL be recorded with a `yields` edge from the
running intent. Only the confirmer SHALL set `confirmed`.

#### Scenario: Confirmed IDOR end to end
- **WHEN** a scripted planner and worker probe the live practice lab and submit a valid IDOR proof
- **THEN** the finding is `confirmed` by the real confirmer, is yielded by the worker's intent, and replays independently

### Requirement: Target actions stay inside the compiled allowlist
Every worker tool that touches a host SHALL pass the existing scope guard before any connection
is made. Out-of-scope requests SHALL be refused and recorded as refused actions. The planner
SHALL have no target-touching tools. Both the planner and worker prompts SHALL restate the
authorization and scope at the top.

#### Scenario: Out-of-scope request refused
- **WHEN** the worker requests a URL on a host outside the allowlist
- **THEN** no request is sent, the action record status is `refused`, and the worker sees the refusal

### Requirement: Planner rounds and stop conditions
The engine SHALL alternate planner rounds with running the highest-priority open intent on one
worker. It SHALL stop when the planner reports the goal met with a confirmed finding id, when the
planner calls `finish`, when the worker-turn budget or round cap is reached, or after two
consecutive rounds that leave no open intent. `goal_met` without a confirmed finding SHALL be
refused.

#### Scenario: Goal met only from evidence
- **WHEN** the planner calls `goal_met` naming a finding that is not confirmed
- **THEN** the call is refused and the run continues

#### Scenario: Stall stops the run
- **WHEN** two consecutive planner rounds create no intent and none is open
- **THEN** the run ends

### Requirement: CLI engine selection
`ares run-red` SHALL accept `--engine planner`, write the same trace and findings outputs as the
other engines, and persist the graph when `--graph` is given. The `react` and `sdk` engines SHALL
behave as before.

#### Scenario: Planner engine via CLI
- **WHEN** `ares run-red --engine planner --target lab001` runs with a scripted model
- **THEN** it exits 0 and writes a confirmed finding and a non-empty trace
