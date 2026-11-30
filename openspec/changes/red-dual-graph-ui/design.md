# Design

## Context

The SDK already supports a file-backed graph. The schema records assets and their run memberships, per-run exploration nodes, directed exploration edges, and links between exploration records and assets. It has no asset-to-asset edge table. A URL extracted from shell text can create a referenced endpoint, while tested coverage depends on stored fact anchors. [Graph schema](../../../src/ares/red/graph/store.py) · [Asset registration](../../../src/ares/red/sdk_engine.py)

## Goals and non-goals

- Let a presenter open the viewer before the graph file exists, select a run when records appear, and explain the stored lineage during a live demo.
- Keep browser-facing fields explicit and safe for projection. Use stable handles such as “Endpoint 12” and “Fact 23” for joins and selection.
- Keep the viewer separate from run scheduling, the writer, and the target-facing tool path. Recorded lineage is the source for the on-screen explanation.

## Decisions

### Read the persisted graph from a separate process

Add a dedicated offline-capable viewer entry point, provisionally `ares graph-view --db <file>`. It starts a loopback-only HTTP server serving bundled frontend assets and a snapshot endpoint. Use a short SQLite read-only transaction for each snapshot so assets, nodes, edges, and anchors come from the same committed view. The viewer bypasses the normal writer constructor because that constructor creates tables. Bind the file path at process startup. Browser input selects a run from the file, with query parameters bound as values.

Polling a compact snapshot lets the existing SDK writer drive the display through its current persistence path. A publish/subscribe channel in the writer would require a new coordination mechanism. A static export would simplify distribution and would require a fresh export to show changes during the run.

### Use a small, allowlisted display projection

Project only stable numeric identifiers, known enum values, graph relationship endpoints, and coverage. Build visible labels from those fields. Use the same per-run definition of tested coverage as the graph store. Apply the projection before serving JSON so text and credentials from either current or older graph files stay outside the browser.

For transient locks, keep the connection short and let the next poll retry. The browser retains the last complete snapshot with a stale indicator. A missing or uninitialized database shows a waiting state. Invalid graph data shows a readable error with no raw SQL or path details in browser responses.

### Lay out the two graphs differently

The asset pane groups records by stored asset type, with compact type counts and visible `Referenced` or `Tested` status. Group headers express a layout convention. The design adds no inferred asset relationships.

The exploration pane uses a left-to-right directed layout with typed cards and labeled connectors. The inspector lists incoming relations, outgoing relations, and stored cross-graph links. Selection highlights the corresponding records in either pane. Use record IDs to keep the selected item and viewport steady during incremental refresh. A keyboard-operable record list and inspector provide another way to follow the same relationships. Stack the panes on narrow screens.

Use a quiet neutral frame, readable type, and a compact live/pause control. Reserve emphasis for active selection, the recorded lifecycle, and available evidence. Show the last successful refresh time as an observation about the viewer. Run activity comes from stored intent states.

The alternatives and review criteria are recorded in [ADR-0017](../../../docs/decisions/0017-live-red-graph-viewer.md).

## Risks and trade-offs

- **Misleading diagrams.** Display recorded direction and relationship names. The asset pane shows a grouped inventory, and cross-graph highlighting requires a stored anchor.
- **Sensitive or untrusted stored values.** Use a positive field allowlist, validate enum values, and render labels as text. Verify that a synthetic fixture containing credentials and markup leaves neither in the browser response.
- **Database contention.** Use a short reader transaction, a bounded lock wait, and one in-flight browser poll. Verify the writer can continue updating its file during a demo.
- **Layout movement.** Keep unaffected cards and selection stable across incremental updates. Test a run that receives new nodes while another record is selected.

## Migration plan

Use the existing graph schema and persistence option. The viewer runs as a separate local process. Existing files work wherever they have the required tables. Validate the UI against a temporary database populated by a synthetic writer before a live demo.
