# Spec Delta

## ADDED Requirements

### Requirement: Persistent summary nodes with membership
A summary SHALL be stored as a `summary` node with its body, its signature and a `covers` edge to
each member. Creating, reusing or superseding a summary SHALL NOT change or delete any member,
edge or evidence. A superseded summary keeps its node but loses its `covers` edges.

#### Scenario: Members intact after folding
- **WHEN** a block of cold facts is folded into a summary
- **THEN** every member node, its evidence and its lineage edges are unchanged and each member has a `covers` edge from the summary

### Requirement: Summary maintenance per round
Each planner round SHALL advance the round counter and update the cold-since stamps. When at
least 20 uncovered nodes are eligible, the uncovered eligible nodes SHALL be grouped and new
blocks folded (minor). When at least 8 summaries are active, all eligible nodes SHALL be
regrouped and reconciled by signature (major). Unchanged blocks are reused without a model call.

#### Scenario: Minor fold at the threshold
- **WHEN** 20 or more uncovered nodes are eligible and form blocks of at least 2
- **THEN** a summary is created for each block

#### Scenario: Summarizer failure is harmless
- **WHEN** the summarizer model call raises an error
- **THEN** no summary or `covers` edge is written and the run continues

### Requirement: Hidden only while covered and cold
The overview SHALL hide a node only while an active summary covers it **and** it is structurally
cold. A covered node that becomes hot again SHALL reappear under the overview's normal rules,
while the summary stays listed. Lookup by id SHALL always return the original evidence.

#### Scenario: Revived member reappears
- **WHEN** a new intent names a covered fact as a parent
- **THEN** that fact is hot, is shown again in the overview, and the summary is still listed

#### Scenario: Folded evidence retrievable
- **WHEN** the planner looks up a hidden member by id or expands its summary
- **THEN** the member's original evidence is returned

### Requirement: Summaries never authorize
A summary SHALL NOT ground an intent or count as evidence for `goal_met`.

#### Scenario: Summary parent refused
- **WHEN** the planner names a summary as an intent's parent
- **THEN** the intent is not created

### Requirement: Reference-faithful overview
The planner overview SHALL show these blocks:
- the goals;
- open intents (up to 30, by priority then age);
- running intents;
- recently settled intents (12, newest first);
- findings with their system verdict (10);
- the newest 20 unhidden facts, newest first;
- active summaries (15, by freshest member).

Intents SHALL show parent ids and yield ids. Older supporting facts SHALL NOT be inlined. Output
SHALL be redacted.

#### Scenario: Older supporting fact reachable by id
- **WHEN** a live intent's parent fact is older than the newest 20 facts
- **THEN** the overview omits that fact's evidence but shows its id as the intent's parent, and looking it up returns the evidence

#### Scenario: Caps
- **WHEN** a run has 40 open intents and 30 facts
- **THEN** the overview lists 30 open intents and 20 facts
