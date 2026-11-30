# Spec Delta

## Purpose

How the Red loop earns an anchor, so asset coverage is trustworthy evidence rather than a
guess. An anchor is graded: a URL merely *mentioned* in a shell command is discovered but not
anchored; a recorded request/response *exchange* with an endpoint anchors the producing fact
(the endpoint was **reached**); and a confirmer-verified side effect anchors the finding (the
required **effect** was verified). A typed HTTP tool, scope-gated exactly like the confirmer's
HTTP, is the only path that records an exchange, and it injects credentials by label so the
model never handles a raw token. Scope enforcement is unchanged.

## ADDED Requirements

### Requirement: A typed HTTP exchange tool, scope-gated and credential-by-label
The system SHALL provide a tool that performs a single HTTP request to a target endpoint as a
named identity and returns a structured exchange (method, URL, status, and a bounded body). The
request host SHALL be scope-checked before the socket opens, identically to the confirmer; an
out-of-scope request SHALL be refused with no network I/O. The identity's credential SHALL be
attached by label, so the raw credential is neither supplied by nor returned to the model.

#### Scenario: An in-scope request returns a structured exchange
- **WHEN** the tool is asked to GET an allowlisted endpoint as a known identity
- **THEN** it attaches that identity's credential, performs the request, and returns the method,
  URL, status, and a bounded body

#### Scenario: An out-of-scope request is refused before any I/O
- **WHEN** the tool is asked to request a host not on the allowlist
- **THEN** it is refused with no network request made, unchanged from the confirmer's scope rule

### Requirement: A recorded exchange marks an endpoint reached (Tier 2)
When the Red loop records a request/response exchange with an endpoint, the system SHALL record
the producing observation as a fact and anchor that fact to the endpoint asset, so coverage
counts the endpoint as **reached**. A URL that only appears in a shell command's text SHALL
register the endpoint asset **without** an anchor (it is *mentioned*, Tier 1, not reached). A
refused or failed exchange SHALL anchor nothing.

#### Scenario: An exchange anchors its endpoint
- **WHEN** the loop performs an HTTP exchange with an endpoint and records it
- **THEN** the endpoint asset exists and a fact is anchored to it (reached)

#### Scenario: A mention does not anchor
- **WHEN** a shell command merely names a URL, with no recorded exchange
- **THEN** the endpoint asset is registered but has no anchor, and coverage does not count it as
  reached

### Requirement: A verified effect anchors the finding (Tier 3)
When the confirmer verifies a finding (its PoC reproduced the required observable side effect),
the system SHALL anchor that confirmed finding to the endpoint asset it concerns, so coverage
can report the endpoint as **effect-verified**. Verdicts SHALL remain owned solely by the
confirmer; a finding that is not `confirmed` SHALL NOT produce an effect-verified anchor.

#### Scenario: A confirmed finding anchors its endpoint
- **WHEN** the confirmer marks a finding `confirmed`
- **THEN** the finding is anchored to the endpoint asset, which coverage reports as
  effect-verified

#### Scenario: An unconfirmed finding does not
- **WHEN** a finding is recorded but the confirmer does not confirm it
- **THEN** no effect-verified anchor is created for its endpoint

### Requirement: Coverage reports the three evidence tiers
`Store.coverage` SHALL report, per run and broken down by asset type, the count of **mentioned**
assets (all discovered), **reached** assets (at least one fact anchored, this run), and
**effect-verified** assets (at least one confirmed finding anchored, this run). The tiers SHALL
be derived from what is anchored (fact vs confirmed finding), require no extra schema column,
and remain scoped to the run.

#### Scenario: Coverage distinguishes mentioned, reached, and effect-verified
- **WHEN** a run has mentioned some endpoints, reached a subset, and had a subset effect-verified
- **THEN** coverage reports the three counts, with reached ≤ mentioned and effect-verified ≤
  reached, by type

### Requirement: Scope still gates every exchange
The HTTP exchange tool SHALL NOT introduce any path that bypasses the scope allowlist, and
SHALL NOT be a way to reach a host the loop could not already reach. The allowlist remains the
sole gate.

#### Scenario: The exchange tool adds no scope bypass
- **WHEN** the HTTP tool is used during a run
- **THEN** every request passes the same scope check as the confirmer, and an out-of-allowlist
  host is refused
