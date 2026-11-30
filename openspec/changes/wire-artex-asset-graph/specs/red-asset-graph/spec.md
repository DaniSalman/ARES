# Spec Delta

## Purpose

The Red loop's use of the **asset layer** of its knowledge graph (ARTEX's world model). As
the agent probes an authorized target, the assets a probe touches — endpoints, services,
hosts, domains — are registered in a global, deduplicated asset graph; the facts the probe
produces are anchored to those assets; and the loop reports how much of the discovered
surface it has reasoned about (coverage) into the per-round digest. The asset graph is
working memory, never a gate: scope enforcement is unchanged.

## ADDED Requirements

### Requirement: Assets are discovered from executed probes
When the Red loop executes a probe against the authorized target, the system SHALL register
the asset(s) that probe touched — at minimum the `endpoint` keyed on `(url, method)` and its
enclosing service, host, and domain — attributed to the current run. Registration SHALL be
idempotent on each asset type's natural key. Assets SHALL be registered only for probes the
scope layer already allowed; registration SHALL NOT execute anything, reach any host, or
influence what the scope layer permits.

#### Scenario: A probe against an endpoint registers it as an asset
- **WHEN** the loop runs a command that requests `GET <base>/api/documents/1` and observes a
  response
- **THEN** the asset graph contains an `endpoint` asset keyed on that URL and `GET`, tied to
  the run, plus the enclosing service/host/domain

#### Scenario: Re-touching the same endpoint does not duplicate it
- **WHEN** a later probe in the same run requests the same `(url, method)` again
- **THEN** no second endpoint row is created; the existing asset is updated in place and still
  lists the run

#### Scenario: A refused (out-of-scope) probe registers no asset
- **WHEN** a command is directed at a host not on the allowlist and the scope layer refuses it
- **THEN** no asset is registered for that probe, and scope enforcement is unchanged

### Requirement: Produced facts are anchored to the assets they concern
An anchor joins the exploration (reasoning) layer to the asset (world-model) layer. Anchoring
SHALL be earned on **attested contact**, NOT created automatically from a URL mentioned in a
shell command: the `red-contact-evidence` capability (ADR-0018) defines when a fact SHALL be
anchored to an endpoint (a recorded request/response exchange) and when a confirmed finding SHALL
be anchored (a verified effect). A URL that only appears in a shell command SHALL register the
endpoint asset without an anchor.

#### Scenario: A recorded exchange anchors its endpoint, a mention does not
- **WHEN** the loop records a request/response exchange with an endpoint
- **THEN** the producing fact is anchored to that endpoint; a URL that was only mentioned in a
  shell command is registered without an anchor (see `red-contact-evidence`)

### Requirement: Coverage of the discovered surface is reported into the digest
The system SHALL compute coverage of the discovered asset surface — the count of assets with
at least one anchored fact ("tested") over the total count of registered assets, broken down
by asset type — and the per-round graph digest SHALL include a compact coverage line. Coverage
SHALL be presented as a floor/progress signal (prefer depth on promising leads), not as the
objective to maximize, and SHALL expose no internal scores.

#### Scenario: The digest reports tested-over-total coverage
- **WHEN** the loop has registered several assets and anchored facts to some of them, and it
  prepares a round's digest
- **THEN** the digest includes a coverage line showing the tested count over the total count
  of discovered assets

#### Scenario: Coverage with no discovered assets is reported safely
- **WHEN** the digest is built before any asset has been registered
- **THEN** the coverage line reports zero discovered assets without error

### Requirement: The asset layer never weakens scope enforcement
Populating the asset graph SHALL NOT introduce any execution path that bypasses
`GuardedRunner` / `ScopeGuard`, and SHALL NOT be a precondition for, or a way to authorize,
reaching any target. The scope allowlist remains the sole gate on what the loop may touch.

#### Scenario: Asset discovery adds no execution path
- **WHEN** the asset-graph wiring is active during a run
- **THEN** every command still passes through the unchanged scope guard, and an out-of-allowlist
  host is refused exactly as before
