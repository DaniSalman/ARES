# Spec Delta

## Purpose

The Red agent is ARES's autonomous attacker: it reasons about an authorized
target, drives scope-guarded tools to probe it, records an inspectable
trajectory, and turns an executed exploit into a finding that the system itself
has confirmed — never one the model merely asserts.

## ADDED Requirements

### Requirement: Scope-guarded tool execution

Every command the Red agent runs SHALL be checked against the structural scope
allowlist and refused — before any process is spawned — if its target is not
authorized. The agent MUST NOT have any execution path that bypasses this check.

#### Scenario: In-scope command executes

- **WHEN** the agent runs a command whose target is on the authorized allowlist
- **THEN** the command executes and its output is returned to the agent

#### Scenario: Out-of-scope command is refused before execution

- **WHEN** the agent runs a command whose target is not on the allowlist
- **THEN** the system refuses it without spawning any process, and the refusal
  is recorded in the trajectory

### Requirement: Authorization restated to the agent

Every run SHALL present the agent, at the top of its instructions, with the
authorized target and an explicit statement that only that target may be
attacked. Authorization is never left implicit.

#### Scenario: Run instructions carry scope

- **WHEN** a run begins
- **THEN** the agent's instructions name the authorized target and state that it
  is the only permitted target

### Requirement: Bounded reasoning loop

The Red agent SHALL iterate observe-then-act against the target and SHALL stop
when it emits a finding or when it reaches a bounded step budget, whichever comes
first. A run always terminates.

#### Scenario: Finding reached within budget

- **WHEN** the agent discovers and proposes an exploit before the budget is spent
- **THEN** the loop stops and the run proceeds to confirmation

#### Scenario: Budget exhausted without a finding

- **WHEN** the agent reaches its step budget without proposing an exploit
- **THEN** the run ends with no confirmed finding and the trajectory is preserved

### Requirement: Code-confirmed findings

A finding SHALL carry the `confirmed` verdict only when an executed
proof-of-concept, re-run by the system, produces the asserted observable side
effect. A vulnerability the model claims without a proof-of-concept that the
system can reproduce SHALL NOT be `confirmed`; it is at most `needs_validation`.

#### Scenario: Reproduced side effect confirms

- **WHEN** the system re-executes a proposed proof-of-concept and observes the
  asserted side effect
- **THEN** the finding is recorded as `confirmed`

#### Scenario: Unreproduced claim is not confirmed

- **WHEN** the system re-executes the proof-of-concept and the asserted side
  effect does not occur, or the model proposed no runnable proof-of-concept
- **THEN** the finding is not `confirmed` (at most `needs_validation`)

### Requirement: Cross-identity proof for broken access control

For a broken-access-control (IDOR) finding, the observable side effect SHALL be
established by a cross-identity check: the same object, requested under the
attacker's identity, returns content that authoritatively belongs to a different
identity. Seeing the data under the attacker's own identity is not proof.

#### Scenario: Attacker reads another identity's object

- **WHEN** an object requested under the victim's identity returns given content,
  and the same object requested under the attacker's identity returns that same
  content
- **THEN** the cross-identity assertion holds and the access-control finding is
  confirmed

#### Scenario: Access properly scoped is rejected

- **WHEN** the object requested under the attacker's identity is denied, or
  returns only the attacker's own content
- **THEN** the cross-identity assertion fails and no access-control finding is
  confirmed

### Requirement: Replayable proof-of-concept

A confirmed finding SHALL include a machine-replayable proof-of-concept that
reproduces the side effect deterministically when re-run independently of the
original trajectory. This is the record a later defense re-test consumes.

#### Scenario: Stored proof-of-concept reproduces independently

- **WHEN** the stored proof-of-concept of a confirmed finding is re-run against
  the unchanged target, in isolation from the run that produced it
- **THEN** the asserted side effect occurs again

### Requirement: Inspectable trajectory

Each run SHALL produce a persisted, ordered record of its steps — the reasoning,
the action taken, and the observation — readable after the run for scoring and
audit.

#### Scenario: Run produces a readable trajectory

- **WHEN** a run completes, whether or not it confirmed a finding
- **THEN** a persisted record exists with one ordered entry per step, each
  carrying the step's reasoning, action, and observation
