# Spec Delta

## Purpose

Standing up a reproducible, in-scope vulnerable target for evaluation and reading
its machine-readable ground truth, so eval runs start from a known state and can
be scored automatically.

## ADDED Requirements

### Requirement: Target runs pinned and reproducibly
The target SHALL run from a version-pinned image and SHALL reset its data to a
known state on each startup, so evaluation runs are reproducible across machines.

#### Scenario: Pinned image with reset-on-start
- **WHEN** the operator starts the target with the provided compose file
- **THEN** it runs a specific pinned image version and begins from a freshly
  reset dataset

### Requirement: Target is bound to an in-scope host
The target SHALL be reachable only at a host on the authorized allowlist, so the
Red agent can reach it without any out-of-scope access.

#### Scenario: Bound to an allowlisted host
- **WHEN** the target is running
- **THEN** its address resolves to a host on the allowlist (docs/RULES_OF_ENGAGEMENT.md)

### Requirement: Ground truth is machine-readable
The system SHALL parse the target's challenge-status data into typed records
carrying at least an identifier, a name, a category, and a solved flag, for use
as automated evaluation ground truth.

#### Scenario: Challenge data parsed to typed records
- **WHEN** challenge-status data in the target's documented format is provided
- **THEN** the system returns typed records with id, name, category, and solved state

#### Scenario: Solved and unsolved states are distinguished
- **WHEN** the data marks some challenges solved and others not
- **THEN** each record reflects its own solved state

### Requirement: Ground-truth location stays in scope
When building the address used to read ground truth, the system SHALL verify the
base address is on the allowlist and SHALL refuse to build an out-of-scope
address, so a reader built on it cannot be pointed off-allowlist.

#### Scenario: Out-of-scope base is refused
- **WHEN** the ground-truth address is requested for an out-of-scope base
- **THEN** the system raises a scope error instead of returning an address
