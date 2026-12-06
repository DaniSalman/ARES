# Operator console

## ADDED Requirements

### Requirement: Live orchestration overview

The local console SHALL show Orchestrator, Red, and Blue together in a primary,
directed graph with Orchestrator visually centered. Each agent SHALL display its
latest known status and a concise current activity. The graph SHALL use only
received events or committed journal state; lack of an update SHALL be shown as
unknown or waiting, not invented progress.

#### Scenario: Handoff during a live run
- **WHEN** an Orchestrator-to-Red or Orchestrator-to-Blue handoff is emitted
- **THEN** the corresponding directed connection is emphasized and labelled
  with the actual reason and timestamp
- **AND** the previous handoff remains inspectable in the run history

#### Scenario: No intermediate native updates
- **WHEN** Red runs as a single long operation without intermediate events
- **THEN** the console shows the last known operation and its age
- **AND** it does not imply that new Red steps were observed

### Requirement: Progressive inspection of real work

The overview SHALL show the current work item and recent changes in a compact
form. Selecting an agent, connection, finding, or work item SHALL open a
read-only inspector with the corresponding available event and journal detail.
Where a defensive diff is recorded, the inspector SHALL show the actual diff,
its candidate/revision identity, and its review state. Missing detail SHALL be
identified as unavailable rather than filled with simulated content.

#### Scenario: Inspect a Blue repair
- **WHEN** Blue produces a diff stored under an immutable evidence reference
- **THEN** the operator can open that candidate from the overview and inspect
  the bounded diff and source revision through a local read-only view
- **AND** the view distinguishes generated, reviewed, built, challenged, and
  selected states from independently verified repair

#### Scenario: Inspect a handoff
- **WHEN** the operator selects a directed connection
- **THEN** the inspector shows the actual sender, recipient, reason, timestamp,
  and available directive or report

### Requirement: Honest status and provenance

The console SHALL visibly distinguish `live`, `recorded`, and `simulated` mode.
It SHALL retain separate labels for a native Red claim, planner review, executed
proof, and independent verification. It SHALL show `confirmed` only when the
existing evidence contract includes an executed PoC and observable effect.

#### Scenario: Reconnect to an active campaign
- **WHEN** a WebSocket client reconnects
- **THEN** the overview and history are rebuilt from the journal-backed replay
- **AND** the active handoff, agent statuses, and inspected record keep stable
  identities where still present

### Requirement: Replaceable Red detail adapter

The console SHALL project Red activity into a source-neutral agent view. A Red
detail adapter SHALL be replaceable behind a documented interface without
changing Orchestrator/Blue graph logic, run controls, or backend scope checks.
The default adapter SHALL work with existing ARES events. An unavailable
optional ARTEX detail source SHALL degrade to the default view.

#### Scenario: Change Red implementation
- **WHEN** a future run identifies ARTEX as its Red implementation
- **THEN** the overview uses the same Red node, statuses, and handoff edges
- **AND** Red-specific detail can be supplied by an ARTEX adapter without
  changing the orchestration view

### Requirement: Safe and accessible details

The console SHALL render event text and diffs as inert text. A detail endpoint
SHALL resolve only recorded artifact identifiers, enforce response size limits,
and exclude secrets and unbounded raw tool output. Graph status and directed
relationships SHALL also be available as keyboard-operable text on narrow
screens. The page SHALL remain usable with reduced motion.

#### Scenario: Untrusted event content
- **WHEN** an event or diff contains markup or a URL-like string
- **THEN** it is displayed as text and cannot execute script, navigate, or
  create an outbound request
