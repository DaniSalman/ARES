---
id: ADR-0017
title: "How should ARES display a graph while it is being recorded?"
status: accepted
date: "2026-11-29"
deciders: ["Requesting maintainer"]
area: [red, tooling]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0017 — How should ARES display a graph while it is being recorded?

## Decision point

The demo needs to show the asset inventory and exploration lineage updating together. The display must distinguish evidence from references and handle file-backed graph data that may contain sensitive values.

## Options

| Option | How it works | Pros | Cons |
| --- | --- | --- | --- |
| A. Separate local browser viewer | Read committed SQLite snapshots and render two linked panes in a local browser. | Fits the existing persistence path. Supports visible lineage and accessible inspection controls. | Adds a small HTTP surface and requires an explicit browser projection. |
| B. Terminal viewer | Read the same snapshots into a terminal interface and inspect relationships through text. | Fits a shell-only session and keeps the UI close to the run console. | Dense lineage is harder to present and cross-graph selection has less space. |
| C. Static export | Export a sanitized snapshot and open it for review. | Simple for an after-action walkthrough. | Updates require new exports, which interrupts a live demo. |
| D. Defer | Inspect the SQLite tables and existing trace directly. | Requires no new component. | The presenter has to assemble evidence and relationships during the demo. |

## Evaluation criteria

1. Keep viewer access local and read-only with a restricted display projection.
2. Show true stored evidence, state transitions, and cross-graph links.
3. Keep the interface readable while updates arrive.
4. Minimize new dependencies and writer changes.

## Evidence

- The existing SDK can persist the graph to a file for inspection. [SDK engine](../../src/ares/red/sdk_engine.py)
- The schema stores exploration edges and cross-graph anchors, while asset types are a registry. [Graph store](../../src/ares/red/graph/store.py)
- Replay payloads can contain authorization headers. The proposed display uses typed IDs and enums instead of serializing full rows. [Replay schema](../../src/ares/findings.py)

## Benchmark needed?

The choice is about demo interaction and engineering effort. A synthetic acceptance test should cover live refresh, read-only behavior, and projection of a graph containing credential sentinels. Compare the two-pane layout with its keyboard-accessible inspector during review.

## Decision

The requesting maintainer approved option A on 29 November 2026. Polling a
read-only snapshot makes the display independent of writer changes. Verification
uses a synthetic database fixture.

## Consequences

The viewer can only reflect committed data. The file-backed run supplies the live view. A referenced endpoint may appear without a cross-graph link, and the UI will show the absence of stored evidence.

## Links

- [OpenSpec proposal](../../openspec/changes/red-dual-graph-ui/proposal.md)
- [Viewer design](../../openspec/changes/red-dual-graph-ui/design.md)
- [Asset graph decision](0016-artex-asset-graph-in-loop.md)
