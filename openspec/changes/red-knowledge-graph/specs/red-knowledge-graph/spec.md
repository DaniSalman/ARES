# Spec Delta

## Purpose

The Red agent's persistent, typed knowledge model: a global graph of discovered assets, a
per-run graph of reasoning (goals, intents, facts, findings), the link between them, and a
structural fact-vs-finding discipline so a vulnerability is only ever recorded as confirmed
when an executed proof-of-concept says so.

## ADDED Requirements

### Requirement: Typed asset records
The system SHALL store discovered assets as typed records, where each asset's type is one
of a fixed set: `root_domain`, `ip`, `subdomain`, `app`, `service`, or `endpoint`. An
asset of an unknown type SHALL be rejected.

#### Scenario: A known asset type is accepted
- **WHEN** a caller registers a `subdomain` asset `app.lab.test`
- **THEN** the asset is stored and retrievable with type `subdomain`

#### Scenario: An unknown asset type is rejected
- **WHEN** a caller registers an asset with type `mainframe`
- **THEN** the registration is rejected with an error and nothing is stored

### Requirement: Idempotent asset upsert with deduplication
Registering an asset that is naturally equal to one already stored SHALL update the
existing record rather than create a duplicate. Natural identity is per-type (for example,
an `endpoint` is identified by its URL and method).

#### Scenario: Re-registering the same asset does not duplicate it
- **WHEN** the same `endpoint` (`GET https://app.lab.test/api/x`) is registered twice from
  two different runs
- **THEN** exactly one asset record exists afterward

#### Scenario: Re-registration merges new attributes
- **WHEN** an `endpoint` is registered first with no parameters and later with a parameter
  list
- **THEN** the single stored record reflects the later parameter list

### Requirement: Assets are shared across runs
An asset SHALL record every run that has touched it, so one physical asset can belong to
many runs without being copied.

#### Scenario: A shared asset accumulates run references
- **WHEN** runs `r1` and `r2` each register the same `ip` asset
- **THEN** the single asset record lists both `r1` and `r2` as having touched it

### Requirement: Asset registration validation guard
The system SHALL reject structurally implausible asset registrations as a correctness
check. This guard SHALL NOT grant or alter authorization scope.

#### Scenario: A bare top-level domain is rejected
- **WHEN** a caller registers a `root_domain` asset `com`
- **THEN** the registration is rejected with an error

#### Scenario: An absurdly wide network range is rejected
- **WHEN** a caller registers an `ip` range covering an implausibly large network (for
  example a `/0` or `/1` CIDR)
- **THEN** the registration is rejected with an error

### Requirement: Typed exploration nodes
The system SHALL store per-run reasoning as typed nodes, where each node's kind is one of a
fixed set: `begin`, `goal`, `intent`, `fact`, `finding`, or `hint`.

#### Scenario: Reasoning nodes are stored by kind
- **WHEN** a run records a `goal`, an `intent`, and a `fact`
- **THEN** each is retrievable for that run with its kind

### Requirement: Typed lineage edges
The system SHALL connect exploration nodes with typed, directed edges drawn from a fixed
set of relations: `spawns`, `derived_from`, `yields`, and `proves`. An edge of an unknown
relation SHALL be rejected.

#### Scenario: Lineage is traversable
- **WHEN** an `intent` is recorded as `derived_from` a `fact`, and later `yields` a
  `finding`
- **THEN** the system can report the `fact` that justified the intent and the `finding` it
  produced

#### Scenario: An intent's lineage must be evidence
- **WHEN** a caller records an `intent` as `derived_from` another `intent`
- **THEN** the edge is rejected, because an intent may only derive from a `fact` or
  `finding`

### Requirement: Validated per-kind state machine
Each node kind SHALL have an explicit set of legal states and legal transitions. An attempt
to move a node to a state that is not a legal transition from its current state SHALL be
rejected without mutating the node.

#### Scenario: A legal transition is applied
- **WHEN** an `intent` in state `open` is transitioned to `running`
- **THEN** the intent's state becomes `running`

#### Scenario: An illegal transition is rejected
- **WHEN** an `intent` already in a terminal state (for example `done`) is transitioned
  back to `running`
- **THEN** the transition is rejected and the intent remains `done`

### Requirement: Intent terminal states distinguish outcome
An `intent` SHALL be able to reach distinct terminal states that record WHY it stopped,
including at least: finished normally, stopped with budget/work remaining, and stopped by
error. These SHALL be distinguishable to a caller.

#### Scenario: An exhausted intent is not reported as done
- **WHEN** an intent stops because it ran out of its step budget mid-investigation
- **THEN** its terminal state is distinguishable from an intent that finished normally

### Requirement: Exploration nodes anchor to assets
An exploration node SHALL be linkable to zero or more asset records, so that the assets a
node concerns are answerable from structure rather than free text.

#### Scenario: A fact is tied to the asset it concerns
- **WHEN** a `fact` is anchored to a `service` asset
- **THEN** querying that asset's anchored nodes returns the fact

### Requirement: Facts carry confidence and evidence
A `fact` SHALL record a `confidence` of either `observed` (seen directly in tool output) or
`inferred` (reasoned, not directly seen), and SHALL carry a non-empty one-line `evidence`
string. A fact missing confidence or evidence SHALL be rejected.

#### Scenario: A fact without evidence is rejected
- **WHEN** a caller records a `fact` with an empty evidence field
- **THEN** the registration is rejected and no fact is stored

#### Scenario: Negative observations are first-class facts
- **WHEN** a run concludes a parameter is not injectable
- **THEN** that conclusion can be stored as a `fact` (for example `confidence: inferred`)
  rather than being lost

### Requirement: Fact and finding are distinct
A `finding` (a vulnerability) SHALL be a different node kind from a `fact` (an observation).
The system SHALL NOT allow an observation alone to be recorded as a finding.

#### Scenario: A suspicion is a fact, not a finding
- **WHEN** a run notes that a parameter "looks injectable" without triggering anything
- **THEN** it may be stored as an `inferred` fact, and SHALL NOT be stored as a finding

### Requirement: A finding is confirmed only through the confirmer
A `finding` SHALL carry a verdict from the project taxonomy `confirmed`,
`needs_validation`, or `rejected`, and SHALL reach the `confirmed` verdict only via ARES's
confirmer acting on an executed proof-of-concept. The graph SHALL NOT expose a way to set a
finding to `confirmed` directly.

#### Scenario: The graph cannot mint a confirmed finding
- **WHEN** a caller attempts to store a `finding` with verdict `confirmed` without a
  confirmer verdict
- **THEN** the attempt is rejected

#### Scenario: A confirmer verdict stamps the finding
- **WHEN** the confirmer returns `confirmed` for an executed proof-of-concept
- **THEN** the corresponding finding is recorded with verdict `confirmed`

#### Scenario: An unproven proof-of-concept does not confirm
- **WHEN** the confirmer returns `needs_validation` for a proof-of-concept with no
  observable cross-identity side effect
- **THEN** the finding is recorded with verdict `needs_validation`, not `confirmed`

### Requirement: Knowledge persists and is queryable
The knowledge graph SHALL persist beyond the lifetime of a single process and SHALL be
queryable after a restart, so a later step can read what an earlier run discovered.

#### Scenario: Knowledge survives a restart
- **WHEN** a run stores assets and facts, the process ends, and a new process opens the
  same store
- **THEN** the previously stored assets and facts are retrievable

### Requirement: The knowledge graph performs no execution
The knowledge graph SHALL be a passive data store. It SHALL NOT execute commands, make
network requests, or otherwise act on a target; scope enforcement remains solely with the
Red agent's guarded runner.

#### Scenario: Storing an asset triggers no target interaction
- **WHEN** an asset or node is registered
- **THEN** no command is executed and no network request is made by the graph
