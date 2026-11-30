# Proposal

## Why

During a demo, the audience needs to see the asset inventory and the exploration DAG develop together. The SQLite database records both layers, but inspecting tables mid-run makes it hard to follow the evidence behind a reported outcome.

## What Changes

- Add a local browser viewer for a file-backed Red graph. It refreshes as the SDK stores new nodes, status changes, and links.
- Put the asset inventory and exploration DAG side by side. Selecting a record shows its stored status and relationships, including cross-graph anchors when present.
- Distinguish referenced assets from assets with recorded test evidence. A missing anchor stays visible as missing evidence.
- Show the recorded goals, facts, intent states, and verdicts through a limited display projection. The lineage shows how the stored evidence connects.
- Preserve a readable graph during refreshes, with stable record IDs, a run selector, and an option to pause the display during a walkthrough.

This is a **v1 demo and audit feature**. Its scope is local, read-only inspection of recorded graph state. Agent controls, target interaction, real-time recommendations, remote hosting, and raw commands, model traces, responses, and replay payloads are outside this change.

## Capabilities

### New Capabilities

- `red-graph-viewer` — a live, read-only view of the asset inventory, exploration lineage, and stored links for a selected run.

### Modified Capabilities

<!-- This proposal adds a viewer capability. -->

## Impact

- A separate local viewer entry point reads a user-selected SQLite file created through the SDK's existing persistence option.
- The display reads a restricted set of columns from the shared graph schema and uses stable typed labels for records. The tool runner, model loop, and confirmer retain their current responsibilities.
- Deterministic verification uses a temporary database populated with synthetic records while the viewer is open.

The design decision is recorded in [ADR-0017](../../../docs/decisions/0017-live-red-graph-viewer.md).
