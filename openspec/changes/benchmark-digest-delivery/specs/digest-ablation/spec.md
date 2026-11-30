# Spec Delta

## Purpose

Measure the effect of delivering graph memory to the model through a controlled live comparison of the same Red loop on repeatable local practice-target states.

## ADDED Requirements

### Requirement: Digest delivery is the sole context treatment
The system SHALL support digest-on and digest-off arms using the same loop, graph recording, tools, grounding checks, model configuration, briefing, and recent-message window. Digest delivery SHALL default to the existing enabled behavior for ordinary runs.

#### Scenario: Matched contexts
- **WHEN** both arms assemble context from the same transcript and graph
- **THEN** they retain identical system instructions and recent messages, and only the enabled arm receives the graph digest

#### Scenario: Graph remains recorded in both arms
- **WHEN** either arm executes a probe or records a finding
- **THEN** the existing graph recorder and evidence rules apply

### Requirement: Paired trials start from equivalent target states
The benchmark SHALL use a fresh disposable target and equivalent identity setup for every trial. It SHALL alternate arm order, enforce configured trial and turn limits, and record readiness failures separately from agent outcomes. It SHALL preserve the original engine-comparison command and the operator's pre-existing target instance.

#### Scenario: Reset fails
- **WHEN** the target cannot be restored to the declared initial state
- **THEN** the runner records an infrastructure failure and does not score that trial as an agent failure

#### Scenario: Budget is exhausted
- **WHEN** a trial reaches its configured turn limit without success
- **THEN** the runner records budget exhaustion and includes the trial in the attempted-outcome denominator

### Requirement: Independent target scoring accompanies intrinsic verdicts
The live benchmark SHALL record the selected challenge's pre-run and post-run oracle state independently of the agent. Success SHALL require the selected initially unsolved challenge to become solved. Intrinsic confirmer verdicts and oracle outcomes SHALL be reported separately, including disagreements and unavailable oracle evidence.

#### Scenario: Confirmer and oracle disagree
- **WHEN** the confirmer emits a confirmed finding while the selected challenge remains unsolved
- **THEN** the report retains both observations and does not count an oracle success

#### Scenario: Oracle is unavailable
- **WHEN** either required oracle snapshot cannot be obtained
- **THEN** the report marks scoring inconclusive and reports the agent trajectory separately

### Requirement: Reports identify the tested configurations
The benchmark SHALL emit per-trial outcomes and aggregate paired results with source revision, target image identity, model identity, budgets, arm order, elapsed time, total steps, first-confirmation step when present, and sample counts. It SHALL record token usage and cost only when supplied by the provider. Shared reports SHALL exclude credentials and raw response bodies.

#### Scenario: Provider omits cost
- **WHEN** the provider supplies no reliable cost for a trial
- **THEN** the report marks cost unavailable and retains measured outcomes and timing

### Requirement: Benchmark setup preserves authorization boundaries
Every target request SHALL use the existing scope checks. The campaign SHALL use the authorized local Juice Shop endpoint and SHALL require an explicit operator decision before stopping or resetting a pre-existing practice-target instance. Model credentials SHALL remain in the existing remote environment.

#### Scenario: Existing target has progress
- **WHEN** the proposed reset would disrupt the operator's existing container
- **THEN** the benchmark waits for the operator's reset arrangement before performing that operation
