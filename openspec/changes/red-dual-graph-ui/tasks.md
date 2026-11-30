# Tasks

Implementation follows human review of this change and the proposed [ADR-0017](../../../docs/decisions/0017-live-red-graph-viewer.md).

## 1. Snapshot reader and local entry point

- [x] 1.1 Add the read-only snapshot reader in `src/ares/graph_viewer/snapshot.py`. Add tests over temporary SQLite files for run membership, direction, anchors, coverage, data redaction, and committed updates.
- [x] 1.2 Wire `ares graph-view` in `src/ares/cli.py` and its loopback-only HTTP server in `src/ares/graph_viewer/server.py`. Validate that the browser cannot change the source file and that an absent file enters a waiting state without being created.

## 2. Linked browser views

- [x] 2.1 Build the two panes and inspector in `src/ares/graph_viewer/static/`. Check typed labels, recorded edge direction, linked and unlinked selection, and referenced versus tested assets against synthetic records.
- [x] 2.2 Add the poll, run selector, pause control, and connection status in the browser viewer. Check that incremental updates preserve selection and that a temporary read error retains the last successful display.
- [x] 2.3 Make graph records and relationships inspectable by keyboard and on a narrow screen. Verify both input modes against the synthetic database, and document the local viewer entry point in `README.md`.

## 3. Demo verification

- [x] 3.1 Run the viewer against a temporary graph while a synthetic writer commits records. Check a run that appears after launch, new nodes and state changes, anchor navigation, launch and pause controls, and credential omission from browser responses. Run targeted tests, Ruff, and strict OpenSpec validation.

## Workflow follow-up

- Record the human decision in ADR-0017 and link the reviewable change to its GitHub task.
- Obtain teammate review before merge. Archive the change after the repository's completion requirements are met.
