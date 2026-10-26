# Spec Delta

## Purpose

Defines how ARES executes external security tools against targets: a single
scope-guarded boundary that refuses out-of-scope targets before any process
starts, captures results safely, and records every scope decision for audit.

## ADDED Requirements

### Requirement: Scope is enforced before execution
The runner SHALL resolve the intended target host and reject it via the scope
guard BEFORE spawning any process, whenever the target is not on the authorized
allowlist. No process may start for an out-of-scope target.

#### Scenario: Out-of-scope target is refused before any process starts
- **WHEN** a caller asks the runner to execute a command against a host not on the allowlist
- **THEN** the runner raises a scope error and spawns no process

#### Scenario: In-scope target is executed
- **WHEN** a caller asks the runner to execute a command against an allowlisted host
- **THEN** the runner runs the command and returns its captured result

### Requirement: Tool output is captured as data
The runner SHALL capture standard output, standard error, the exit code, and the
run duration, and SHALL return them as data without interpreting or executing any
part of the output.

#### Scenario: Result carries captured streams and exit code
- **WHEN** an in-scope command completes
- **THEN** the returned result contains its stdout, stderr, and exit code

#### Scenario: Oversized output is bounded
- **WHEN** a command emits more output than the capture limit
- **THEN** the runner truncates the captured output to the limit rather than growing without bound

### Requirement: Execution is time-bounded
The runner SHALL enforce a timeout and terminate a command that exceeds it,
surfacing the timeout to the caller rather than blocking indefinitely.

#### Scenario: A command exceeding the timeout is terminated
- **WHEN** a command runs longer than the configured timeout
- **THEN** the runner terminates it and reports the timeout

### Requirement: Scope decisions are auditable
The runner SHALL record each scope decision (the target and whether it was
allowed or denied) so a run can be reviewed for scope adherence after the fact.

#### Scenario: A denied target is recorded
- **WHEN** the runner refuses an out-of-scope target
- **THEN** the denial, with the target, is recorded in the run's audit record
