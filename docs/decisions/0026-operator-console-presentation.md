---
id: ADR-0026
title: "How should the operator console present the live Red, Orchestrator, and Blue loop?"
status: proposed
date: "2026-12-05"
deciders: []
area: [tooling]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0026 — How should the operator console present the live loop?

## Decision point

The four-column console makes the handoff route and current work hard to read.
The loop also needs a way to inspect real Blue code without implying that a
selected patch has been independently verified. Red-specific details may later
come from ARTEX, while the ARES scope guard and graph remain common.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Graph-first overview with an inspector and journal-bound diff endpoint** | Three common agent nodes, explicit directed handoffs, details on selection; fetch only a recorded candidate artifact. | Makes the flow visible, keeps the first screen sparse, preserves artifact provenance, and allows a Red detail adapter. | Adds a projection and read-only endpoint; needs browser layout review. |
| **B. Keep the four-column dashboard and add badges** | Surface status within the existing columns. | Small UI change. | The route still spans columns and code remains detached from work identity. |
| **C. Promote the existing full-screen graph overlay** | Open a separate graph over the dashboard. | Reuses work already in the branch. | Hides the graph until opened and keeps two competing views; the overlay hard-codes CAI. |
| **D. Embed or copy ARTEX's frontend** | Use ARTEX presentation inside the Red area. | Could expose native Red detail. | ARTEX's local panel was unavailable for inspection, and its layout, license, and integration boundary need separate review. |
| **E. Defer the redesign** | Keep the current console. | No implementation cost now. | Operators still cannot follow the live handoff and inspect the recorded diff from the overview. |

## Evaluation criteria

Scope safety and honest evidence claims first; then the ability to see current
communication and inspect underlying work; then accessibility and ease of
replacing Red detail; then implementation effort.

## Evidence

- Ibrahim's merged UI in `origin/main:ui/index.html` uses four dense columns.
- The live branch's `src/ares/game/console.py` already projects committed journal
  actions into events; `src/ares/game/blue_adapter.py` stores a diff reference.
- The existing graph overlay is uncommitted, hidden behind a button, and labels
  Red as CAI. Its edits are preserved in the worktree.
- The local ARTEX panel at `127.0.0.1:18787` could not be reached during review;
  this record makes no claim about its current visual layout.
- The OpenSpec proposal and tests are at
  `../../openspec/changes/redesign-operator-console/`.

## Benchmark needed?

No performance or agent-quality claim is made. The layout and adapter are
reversible. The journal-bound endpoint has focused tests for missing IDs,
oversized content, and secret-bearing content. Browser checks remain pending.

## Current lean (not a decision)

Option A. It gives the operator a shared graph while keeping ARTEX-specific
details behind a replaceable Red interface.

## Decision

Pending the tooling owner's decision. The OpenSpec proposal was approved for
implementation; that approval is not recorded here as ADR ratification.

## Consequences

The implementing PR remains draft until this record is accepted. Future ARTEX
detail integration needs its own source and license review and must preserve the
ARES scope guard.

## Links

- OpenSpec: [redesign-operator-console](../../openspec/changes/redesign-operator-console/design.md)
- Code: [console](../../ui/index.html), [journal projection](../../src/ares/game/console.py)
- Related decisions: [ARTEX as Red](0022-artex-as-red-via-adapter.md)
