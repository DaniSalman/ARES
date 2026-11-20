# Seeded-vuln eval runner

## ADDED Requirements

### Requirement: Lab manifest schema

The system SHALL provide a validated machine-readable manifest
(`labs/owasp/manifest.yaml`) that catalogs every OWASP lab fixture under
`labs/owasp/tier-*/NNN-<slug>/`. Each entry SHALL carry `id`, `slug`, `tier`,
`tier_dir`, `path`, `title`, `owasp`, `cwe` (list), `vuln_class`, `host`, `port`,
`target_endpoint`, `src_dir`, `fixed_dir`, `poc`, `oracle`, and
`needs_npm_install`, and MAY carry `cve`, `secondary_service`, and `notes`. The
`host`, `port`, and `target_endpoint` fields SHALL be allowed to be null for a
CLI-only lab that opens no socket.

#### Scenario: Manifest loads and validates

- **WHEN** the runner loads `labs/owasp/manifest.yaml`
- **THEN** every entry is parsed into a validated model with all required fields
  present
- **AND** loading fails with a clear error if any required field is missing or
  `vuln_class` is unknown

#### Scenario: Manifest matches the tree

- **WHEN** the manifest is validated against the repository
- **THEN** each entry's `path` exists and contains its `src_dir/`, `fixed_dir/`,
  and `poc` script
- **AND** a CLI-only entry (null `host`/`port`) is accepted without a target

### Requirement: Scope-guarded lab execution

The runner SHALL execute every lab only through the scope guard. Before any lab
process is spawned, the lab's resolved target host SHALL be checked against the
allowlist (`ScopeGuard.check` via `GuardedRunner`), and a target that is not on
the allowlist SHALL be refused with no process spawned. The runner SHALL contain
no execution path that reaches a subprocess without this check, and SHALL NOT
modify scope semantics.

#### Scenario: In-scope lab runs

- **WHEN** the runner executes a lab whose target (e.g. `127.0.0.1:4008`) is on
  the allowlist
- **THEN** the scope check passes and the lab's `poc.sh` is executed through
  `GuardedRunner`

#### Scenario: Out-of-scope lab is refused

- **WHEN** a manifest entry's target is not on the allowlist
- **THEN** `ScopeGuard` raises `ScopeError` before any process spawns
- **AND** the runner records the entry as refused and emits no confirmed finding
  for it

### Requirement: GuardedRunner executes after the scope check

`GuardedRunner.run` SHALL run the provided argv as a real subprocess
(`shell=False`, with a timeout, capturing stdout and stderr into a `ToolResult`)
only after `self.guard.check(target)` has passed. The scope check SHALL remain the
first action, so an out-of-scope target raises before any process is spawned.

#### Scenario: Allowed target spawns the process

- **WHEN** `GuardedRunner.run(argv, target="127.0.0.1:4008")` is called with an
  in-scope target
- **THEN** the scope check passes and the argv runs as a subprocess
- **AND** a `ToolResult` with the return code, stdout, and stderr is returned

#### Scenario: Disallowed target never spawns

- **WHEN** `GuardedRunner.run(argv, target="evil.example")` is called with an
  out-of-scope target
- **THEN** `ScopeError` is raised before the subprocess is created

### Requirement: Oracle maps a reproduced lab to a confirmed Finding

The runner SHALL apply each lab's oracle: a lab counts as reproduced-and-fixed
only when its `poc.sh` exits 0 AND its output contains both a `CONFIRMED` marker
and a `FIX VERIFIED` marker (tolerating lab 011's `ReDoS CONFIRMED` wording). A
reproduced lab SHALL be mapped to a `Finding` carrying a `ProofOfConcept` (the
reproduction vector, the observed side effect, and trimmed raw evidence), and only
such a lab SHALL receive the `confirmed` verdict. A lab that did not fully
reproduce SHALL NOT be marked `confirmed`.

#### Scenario: Reproduced lab yields a confirmed finding with a PoC

- **WHEN** a lab's `poc.sh` exits 0 and prints both `CONFIRMED` and `FIX VERIFIED`
- **THEN** the runner emits a `Finding` with `verdict=confirmed` and a non-null
  `ProofOfConcept` describing the observed side effect

#### Scenario: Non-reproduced lab is not confirmed

- **WHEN** a lab's `poc.sh` exits non-zero or prints `not reproduced` /
  `FIX FAILED`
- **THEN** the runner does NOT emit a `confirmed` finding for that lab
- **AND** the result is recorded as `needs_validation` or `rejected` instead

### Requirement: Aggregate seeded-set outcome

The runner SHALL return a structured per-lab result list plus an aggregate
outcome (`reproduced X/Y, confirmed X/Y`) over the manifest, so the eval harness can report the
seeded-set outcome score defined in `docs/EVALUATION.md`.

#### Scenario: Full manifest run reports 12/12

- **WHEN** the runner is run over the 12-lab manifest in an environment where all
  labs reproduce
- **THEN** it returns 12 confirmed `Finding`s, each with a `ProofOfConcept`
- **AND** the aggregate reports `reproduced 12/12, confirmed 12/12`
