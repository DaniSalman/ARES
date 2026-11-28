# Spec Delta

## Purpose

The Red loop's use of the knowledge graph as working memory: a verified probe's new
observations are linked to the intent that produced them (back edge); an intent is only
authorized to run when it is grounded in a verified fact (precondition); the running loop
externalizes its state to the graph and feeds the model a compact graph digest instead of
the raw transcript; and the loop can be pointed at a configured in-scope containerized
target for an end-to-end run. Scope enforcement is unchanged.

## ADDED Requirements

### Requirement: Intent-to-fact back edge
The system SHALL provide a typed lineage relation from an `intent` to a `fact` it produced,
so a verified probe's new observations are linked to the intent that discovered them. For
this relation the parent SHALL be an `intent` and the child SHALL be a `fact`; any other
parent or child kind SHALL be rejected. Facts remain append-only (a back edge always
targets a newly created fact), so the graph stays acyclic.

#### Scenario: An intent links to the fact it produced
- **WHEN** a run records an `intent`, then records a resulting `fact` connected to it by the
  back-edge relation
- **THEN** the `fact` is reachable from the `intent` along that relation

#### Scenario: A back edge with a non-intent parent is rejected
- **WHEN** a caller adds a back edge whose parent is a `fact` (not an `intent`)
- **THEN** the edge is rejected with an error and nothing is stored

### Requirement: Grounded-intent precondition
An `intent` SHALL NOT be authorized for execution unless it is grounded in at least one
verified fact — a `fact` with confidence `observed` or state `origin` — or a `confirmed`
finding. Authorizing an ungrounded intent SHALL be rejected, leaving the intent
unauthorized. A fact of confidence `inferred` alone SHALL NOT satisfy the precondition.

#### Scenario: A grounded intent can be authorized
- **WHEN** an `intent` is justified by a `derived_from` edge to an `observed` fact and is
  moved to its authorized/running state
- **THEN** the transition is allowed

#### Scenario: An ungrounded intent cannot be authorized
- **WHEN** an `intent` with no justifying fact is moved to its authorized/running state
- **THEN** the transition is rejected and the intent stays unauthorized

#### Scenario: Inferred-only grounding does not authorize
- **WHEN** an `intent` is justified only by a fact of confidence `inferred`
- **THEN** authorizing it is rejected

### Requirement: The loop externalizes run state to the graph
During a run, the Red loop SHALL persist its discovered facts, its intents, and its
findings to the knowledge graph as they occur, with findings reaching a `confirmed` verdict
only through the existing confirmer, so the run's state is durable and queryable rather than
living only in the transcript.

#### Scenario: A run writes its state to the graph
- **WHEN** the Red agent runs against a target, makes observations, and produces a confirmed
  finding
- **THEN** the graph for that run contains the corresponding `fact`s, `intent`s, and the
  `finding` stamped with the confirmer's verdict

### Requirement: The loop feeds the model a graph digest
Each round, the Red loop SHALL assemble the model's context from a compact digest of the
run's graph — the current goal, the run's verified facts, open/pending intents, and active
hints — together with a bounded recent-transcript tail, rather than the unbounded full
transcript.

#### Scenario: Context is built from the digest, not the whole transcript
- **WHEN** the loop prepares a round's model input
- **THEN** the input includes the current goal and the run's verified facts drawn from the
  graph, and does not include the entire prior transcript verbatim

### Requirement: Scope still gates every target
Pointing the Red agent at a configured containerized target SHALL be allowed only when that
target is on the scope allowlist. The graph wiring SHALL NOT introduce any execution path
that bypasses `GuardedRunner` / `ScopeGuard`.

#### Scenario: A configured in-scope target can be run
- **WHEN** `ares run-red` is pointed at a configured target whose host is on the allowlist
- **THEN** the run proceeds against that target

#### Scenario: An out-of-allowlist target is refused
- **WHEN** a run's command is directed at a host that is not on the allowlist
- **THEN** the tool layer refuses the command, unchanged from today

### Requirement: DAG on/off A/B measurement
The system SHALL provide a command that runs the Red loop over one authorized target with
both the graph-backed engine and the transcript-only baseline engine, for a configurable
number of trials per engine, and reports each engine's confirmed-PoC success rate and
rounds-to-success, so the effect of the DAG can be measured. A trial counts as a success only
when it produces a finding the confirmer marked `confirmed`.

#### Scenario: The A/B reports per-engine results
- **WHEN** the A/B runs N trials of each engine against a target
- **THEN** the report gives, for each engine, how many trials produced a confirmed finding and
  the trajectory rounds on the successful trials

#### Scenario: Scope still gates the A/B
- **WHEN** an A/B trial's command is directed at a host not on the allowlist
- **THEN** the tool layer refuses it, unchanged
