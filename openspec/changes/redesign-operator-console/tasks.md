# Tasks

Each task is one PR-sized unit and should take at most roughly half a day.
All are under the operator-console story (`area:tooling`); each implementing PR
links its own task issue, this OpenSpec change, and the accepted tooling ADR.

- [x] **1. Build the graph-first shell and display projection.** In
  `ui/index.html` and `tests/app/console.test.cjs`, reconcile the existing
  uncommitted graph overlay into a primary centered Orchestrator/Red/Blue
  canvas. Derive directed handoffs and agent activity from the current event
  bus, preserve source mode and reconnect replay, and make the graph and
  inspector keyboard accessible. Acceptance: simulated and live snapshots
  render the same normalized structure, and stale/missing updates are labelled
  honestly.
- [x] **2. Expose journal-linked work and defensive code detail.** In
  `src/ares/game/console.py`, `src/ares/app/events.py`, `src/ares/app/server.py`,
  and relevant tests, project stable candidate/revision references and add a
  bounded read-only resolver for Blue's stored diff reference. Acceptance: a
  live candidate's real diff and review state can be inspected; arbitrary
  paths/IDs, overlong output, and secret-bearing content cannot be served;
  `review_selected` is never labelled verified.
- [x] **3. Finish progressive detail and the Red adapter seam.** In
  `ui/index.html`, `ui/README.md`, and console tests, add compact work/history
  controls, inspector tabs for available code/evidence/logs, a default Red
  detail adapter, and a documented replacement interface. Acceptance: Red
  implementation labels are data-driven, no ARTEX UI code is imported, all
  detail is reachable by keyboard and on narrow screens, and unavailable
  detail is plainly identified.
- [ ] **4. Verify the running console.** Use the existing local app and a
  recorded campaign fixture; check wide/narrow layouts, reduced motion,
  handoff direction, reconnection, and actual diff inspection. Update the
  console documentation with the observed behavior and limitations. Acceptance:
  the running page follows journal events without fabricated activity and the
  relevant tests pass.
