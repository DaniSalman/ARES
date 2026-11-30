# Spec Delta

## Purpose

Let operators follow the recorded asset inventory and exploration lineage of a Red run as the graph is saved. The viewer supports live demos and evidence audits.

## ADDED Requirements

### Requirement: Local read-only graph access

The viewer SHALL read an explicitly selected file-backed ARES graph in read-only mode and serve the display only on loopback. Its interface SHALL provide inspection controls only.

#### Scenario: Open the viewer before a run begins
- **WHEN** the selected database does not yet exist or its graph schema is still being initialized
- **THEN** the viewer displays a waiting state and opens the graph once the file is ready
- **AND** the viewer creates no database file

#### Scenario: The graph file is chosen at launch
- **WHEN** the browser requests a snapshot
- **THEN** the viewer reads only the selected file and the request cannot change that file or initiate agent, replay, or target actions

### Requirement: Consistent live updates

The viewer SHALL refresh the selected run from committed snapshots. It SHALL keep record selections and positions stable when their IDs remain present. A transient read error SHALL preserve the last successful snapshot with a visible connection status.

#### Scenario: A writer commits new graph records
- **WHEN** a running writer commits nodes, edges or state changes
- **THEN** the viewer shows the records in a subsequent automatic refresh without a page reload

#### Scenario: A walkthrough pauses the display
- **WHEN** the operator pauses refresh
- **THEN** the visible snapshot stays fixed and resuming returns to the current stored state

### Requirement: Asset inventory represents recorded evidence

The asset pane SHALL group the selected run's related assets by stored type and show their recorded evidence status. An asset SHALL appear as tested only when the stored evidence for the selected run supports that status.

#### Scenario: A referenced endpoint has no recorded evidence
- **WHEN** the run contains a referenced endpoint and no fact anchored to it in that run
- **THEN** the endpoint appears as referenced and contributes zero to tested coverage

### Requirement: Exploration lineage reflects stored relationships

The exploration pane SHALL display stored node kinds, states, confidence, and applicable verdicts for the selected run. Directed connections SHALL show the corresponding stored relation and its direction.

#### Scenario: A run records an evidence chain
- **WHEN** an origin fact leads to an intent and the intent produces an observation
- **THEN** the viewer shows the stored nodes and directed relations
- **AND** each node displays its own stored state and applicable confidence or verdict

#### Scenario: An intent was refused
- **WHEN** the graph records a blocked intent
- **THEN** the viewer identifies its blocked state

### Requirement: Stored anchors link the panes

The viewer SHALL highlight and navigate between assets and exploration records through stored anchors for the selected run.

#### Scenario: Select a node with no anchor
- **WHEN** a fact or intent has no recorded anchor
- **THEN** the viewer shows that the record has no asset link

#### Scenario: Select a node with a stored anchor
- **WHEN** a recorded fact in the selected run is anchored to a displayed asset
- **THEN** selection shows the connection and allows navigation to the linked record

### Requirement: The browser receives display fields only

The viewer SHALL send only the fields needed for record identity, type, state, confidence, verdict, relationships, and coverage. The browser response SHALL omit raw labels, commands, observations, target locators, credentials, reasoning transcripts, and replay payloads.

#### Scenario: A graph contains sensitive free-form data
- **WHEN** the database contains replay credentials or a token in a legacy label, asset attribute, or observation
- **THEN** the viewer's page and snapshot response contain none of those values

### Requirement: Graph details remain accessible

The viewer SHALL make record selection and relationship inspection available through keyboard-operable controls and visible text in addition to diagram styles.

#### Scenario: Inspect the graph without using the diagram
- **WHEN** the operator navigates by keyboard or uses a narrow screen
- **THEN** the asset inventory, exploration records, and their stored relationships remain inspectable
