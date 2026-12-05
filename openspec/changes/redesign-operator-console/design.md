# Design: graph-first operator console

## Visual hierarchy

The header contains ARES, the engagement, mode (`LIVE` / `RECORDED` /
`SIMULATED`), connection state, and one run control. The main canvas is a
balanced three-node graph: Red at left, Orchestrator in the center, Blue at
right. Directed edges carry the latest real message and pulse only for a newly
received handoff. Below it, a narrow work rail shows the active finding or
candidate and a short chronological history. A right-side inspector opens on
selection and closes back to the overview. On narrow screens the graph becomes
an ordered, text-linked sequence with the same controls and detail.

```text
ARES / campaign                                    LIVE  ● connected  [Pause]

       ┌─────────────┐      ┌──────────────────┐      ┌─────────────┐
       │ RED         │◀────▶│ ORCHESTRATOR     │◀────▶│ BLUE        │
       │ assessing…  │      │ reviewing F-12… │      │ waiting     │
       └─────────────┘      └──────────────────┘      └─────────────┘
          latest message ── select an edge to inspect ── latest message

  CURRENT  F-12 · review accepted       RECENT  discovery → review → repair
                                         [History] [Evidence] [Code]
```

Use a quiet charcoal canvas, thin structural lines, restrained amber for the
orchestrator, red and blue only for their agents, and stronger color only on the
active edge. Keep typography compact and legible, with generous spacing between
the three nodes. Animate an observed transition briefly, then let it settle;
respect reduced-motion preferences.

Initial view uses one line of activity per node. Full messages, step
observations, log entries, scopes, usage, evidence, and code are inside the
inspector. Dense information is available through explicit `Inspect`, `Code`,
`Evidence`, and `History` controls. No decorative counters imply progress.

## State and event projection

Keep `ARES.bus` and the WebSocket snapshot/replay path. Build one pure display
projection keyed by run and stable event/journal identities. It consumes
`run_state`, `agent_status`, `handoff`, `step`, `finding`, `loop_state`, `usage`,
and `log`; it does not infer a handoff from adjacent agent statuses. Reconnect
replaces the projection from replay rather than appending duplicates. Connection
loss retains the last snapshot with a stale marker. A long-running one-shot Red
operation displays its last observed activity and elapsed age.

The live campaign projection in `src/ares/game/console.py` should emit explicit
work/candidate identities and Red implementation metadata where recorded. A
real Blue diff already has an immutable `diff_ref` in `blue_adapter.py`; expose
that reference through a bounded read-only resolver tied to the active journal
and candidate. Never accept arbitrary paths, hashes, URLs, or model-provided
text as fetch destinations. Return escaped, line-limited code text, revision,
and review state. If a safe resolver cannot be built for the first UI PR, the
Code control must show `No diff available` until the resolver PR lands.

The existing `step`/`DIFF:` path remains useful for the simulated replay, but
is not evidence of a live patch. Source mode is always present alongside that
content. The UI preserves the four separate status axes in the campaign
contract. It never derives `confirmed` from native ARTEX status or
`verified_fixed` from `review_selected`.

## Red detail seam

Define a frontend interface such as
`{ id, label, supports(run), renderSummary(model), renderDetails(model, mount) }`
with a default ARES implementation. The common graph receives only normalized
`AgentView` fields: status, activity, last observed time, implementation label,
and linked work IDs. An ARTEX-specific adapter may later use approved API data
for its inspector. ARTEX's AGPL frontend is not copied or embedded by this
change. The provider must not introduce a new network route or bypass the ARES
scope guard.

## Design choices for human review

| Choice | Options | Lean, not decided |
|---|---|---|
| Primary layout | Graph-first canvas; dense column dashboard; overlay graph | Graph-first canvas, because the handoff path is the user's first question. |
| Red integration | Common event projection with detail adapter; ARTEX iframe; copied ARTEX UI | Common projection, with an optional future adapter. It preserves the product and license boundary. |
| Code detail | Inline raw diff event; journal-bound read-only artifact endpoint; no live diff | Journal-bound endpoint with size and record checks. The existing immutable diff reference makes it feasible. |

Record accepted choices in a tooling ADR before the implementing PR is merged.
The current worktree contains uncommitted graph-overlay and test edits; apply
work must reconcile those edits explicitly rather than overwrite them.

## Verification

- Deterministic projection tests: handoff direction, out-of-order status,
  reconnect replay, stale connection, one-shot Red, and status provenance.
- Server tests: only a journal-linked diff ID can resolve; unknown IDs and
  arbitrary paths fail; size and secret filtering hold.
- Browser checks: wide and narrow layout, keyboard inspector access, reduced
  motion, inert markup, live/recorded/simulated labels, and honest missing diff.
- A live campaign smoke test confirms the graph updates only as journal entries
  arrive and that a real Blue diff appears after its immutable reference exists.
