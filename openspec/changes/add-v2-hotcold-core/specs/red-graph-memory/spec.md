# Spec Delta

## Purpose

Defines the v2 Red planner's structural memory over one run's exploration graph. It decides
which nodes a live investigation still depends on (hot), which nodes are no longer needed
(cold), and when a cold node may be summarized, without deleting any evidence.

## ADDED Requirements

### Requirement: Live intents
The classification SHALL treat an intent as live when its state is `open`, `running` or
`paused`. An intent in any other state, such as `done`, `blocked`, `exhausted`, `stopped` or
`deleted`, SHALL be settled. Nodes of other kinds are never live.

#### Scenario: Paused intent is live
- **WHEN** an intent is in state `paused`
- **THEN** it is live and is in the hot set

#### Scenario: Settled intent is not live
- **WHEN** an intent is in state `done`, `blocked`, `exhausted`, `stopped` or `deleted`
- **THEN** it is not live

### Requirement: Hot set by ancestry
The hot set SHALL contain every live intent and every ancestor of a live intent. Ancestors are
reached by following lineage edges from child to parent along every relation except `covers`.
Edges whose endpoints are not both in the classified node set SHALL be ignored.

#### Scenario: Supporting chain of a live intent stays hot
- **WHEN** fact F1 is the `derived_from` parent of a settled intent I0 that `produces` fact F2, and F2 is the `derived_from` parent of live intent I1
- **THEN** I1, F2, I0 and F1 are all hot

#### Scenario: Every non-covers relation carries heat
- **WHEN** a live intent's parent is linked to it by any of `derived_from`, `produces`, `yields`, `proves` or `spawns`
- **THEN** that parent is hot

#### Scenario: A covers edge never carries heat
- **WHEN** the only path from a node to a live intent goes through a `covers` edge
- **THEN** that node is not hot because of that path

### Requirement: Live intents' direct children stay hot
The hot set SHALL also contain every direct child of a live intent, for example the facts a
running intent has just produced. It SHALL NOT contain deeper descendants unless they are hot
for another reason.

#### Scenario: Fresh fact of a running intent
- **WHEN** a running intent `produces` fact F
- **THEN** F is hot

### Requirement: Only intents and facts can be cold
A node SHALL be structurally cold when its kind is intent or fact and it is not in the hot set.
This applies in any state, including `origin` and `dismissed` facts. Finding, goal, hint and
begin nodes, and any summary node, SHALL never be structurally cold.

#### Scenario: Cold origin fact
- **WHEN** the `origin` fact has no live descendant through a non-`covers` path and is not a child of a live intent
- **THEN** it is structurally cold

#### Scenario: Finding is never cold
- **WHEN** a finding is not in the hot set
- **THEN** it is not structurally cold

### Requirement: Independent branches stay independent
The classification SHALL heat only what a live intent structurally depends on. Recency, creation
order and the existence of other live work SHALL NOT keep an unrelated branch hot.

#### Scenario: Finished branch goes cold while another branch continues
- **WHEN** intent I1 (derived from fact Fa) is settled and intent I2 (derived from fact Fb) is live, and the branches share only the `origin` fact
- **THEN** I1, Fa and I1's produced facts are structurally cold, while I2, Fb and the `origin` fact are hot

#### Scenario: New work on one branch does not heat the other
- **WHEN** new live intents are derived only from branch B's facts for several rounds
- **THEN** branch A's nodes stay structurally cold throughout

### Requirement: Shared dependencies stay hot while needed
A node that supports both a settled branch and a live intent SHALL stay hot while that intent is
live. It SHALL become structurally cold only once no live intent depends on it.

#### Scenario: Shared fact outlives the finished branch
- **WHEN** fact Fs is a parent of settled intent I1 and of live intent I2
- **THEN** Fs is hot; and after I2 settles, Fs becomes structurally cold

### Requirement: Cold-since stamp
For each planner round the classification SHALL produce, from the previous stamps, an updated
set of cold-since stamps. A structurally cold node without a stamp SHALL be stamped with the
current round. A stamped node that is still cold SHALL keep its original stamp. A stamped node
that is no longer cold SHALL lose its stamp.

#### Scenario: Stamp is not refreshed while cold
- **WHEN** a node was stamped at round 3 and is still structurally cold at round 7
- **THEN** its stamp is still 3

#### Scenario: Reheating clears the stamp
- **WHEN** a stamped node becomes hot again, for example because a new live intent names it as a parent
- **THEN** its stamp is removed, and if it later goes cold again it is stamped with that later round

### Requirement: Eligibility after R continuous cold rounds
A node SHALL be eligible for summarization only when it is structurally cold in the current
round and has a cold-since stamp at least R rounds old. R SHALL default to 6.

#### Scenario: Not eligible after 5 rounds, eligible after 6
- **WHEN** a node is stamped cold at round r and stays structurally cold
- **THEN** it is not eligible at round r + 5 and is eligible at round r + 6

#### Scenario: Reheated node starts counting again
- **WHEN** a node cold since round r turns hot at round r + 4 and goes cold again at round r + 5
- **THEN** it is not eligible before round r + 11

#### Scenario: Cold origin becomes eligible
- **WHEN** the `origin` fact stays structurally cold for 6 rounds
- **THEN** it is eligible

### Requirement: Deterministic and side-effect free
The classification SHALL depend only on the supplied nodes, edges, previous stamps, current
round number and R. The same inputs SHALL always give the same outputs. It SHALL NOT read or
write storage, call a model, or contact any host.

#### Scenario: Repeatable result
- **WHEN** the classification runs twice on the same inputs
- **THEN** both runs return the same hot set, cold set, stamps and eligible set
