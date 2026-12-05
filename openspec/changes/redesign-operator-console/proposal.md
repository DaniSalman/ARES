# Redesign the live operator console

> AUTHORIZATION & SCOPE: This change displays the ARES course project's existing
> run and journal data. Red/Blue operations remain restricted to the targets in
> `docs/RULES_OF_ENGAGEMENT.md` by the existing pre-execution guard. The console
> does not expand the allowlist or turn a model or native-agent claim into a
> confirmed vulnerability; confirmation still requires an executed PoC with an
> observable side effect.

## Why

The operator console introduced by Ibrahim on `origin/main` (`8f9fa2f`) shows
conversation, agents, trajectory, and findings in four dense columns. The live
campaign branch already projects its journal into the console's event bus, but
the current page makes it hard to see which agent is active, what the
orchestrator asked it to do, and which finding or patch that work concerns. A
work-in-progress graph is hidden in a full-screen overlay and hard-codes CAI as
Red. The visible status and the underlying evidence are separated.

## What changes

- Make a three-node Orchestrator / Red / Blue graph the primary view, with the
  orchestrator centered and directed links showing actual handoffs. Each node
  shows its current state and one concise activity line.
- Put the current work item and recent transitions beside the graph. Selecting
  a node, edge, work item, or finding opens an inspector with journal-backed
  detail, including available defensive diffs and source revision identities.
- Keep the first screen sparse. Move transcripts, logs, scope details, usage,
  and full evidence into progressive disclosure; retain keyboard and narrow
  screen access to every status and relationship.
- Introduce a small display adapter for Red-specific details. The default
  adapter uses ARES events. A later ARTEX adapter may populate a Red inspector
  or offer a same-origin link to an ARTEX view without changing graph layout,
  controller semantics, or scope enforcement.
- Preserve live, recorded, and simulated modes, replay on reconnect, and the
  distinction among reported, review-accepted, confirmed, review-selected, and
  independently verified states.

## Scope

This is a **v1 operator visibility change** for one Red agent, one Blue agent,
and one orchestrator. It changes the local, loopback console and its read-only
event/detail projection. It does not add agents, execute new tools, change Red
or Blue behavior, alter target scope, import ARTEX frontend source, or publish
the console remotely. Direct ARTEX UI embedding is future work and requires a
separate integration review.

## Impact

Likely touch points are `ui/index.html`, `ui/README.md`,
`src/ares/game/console.py`, `src/ares/app/events.py`, and the existing app and
console tests. The journal remains the source of truth. A bounded, read-only
detail endpoint may be added if a real Blue diff cannot safely travel in the
existing event stream. Existing local controls retain their meaning.

## Reference evidence

- Ibrahim's merged console: `origin/main:ui/index.html` and `ui/README.md`;
  `origin/tooling/task/operator-console` has the same starting page.
- Current live branch: `tooling/story/adversarial-loop` at `500e2f7`, plus
  uncommitted graph-overlay edits that this proposal does not overwrite.
- `src/ares/game/console.py` projects journal events but currently emits no
  real Blue diff; `blue_adapter.py` stores a content-addressed diff reference.
- The local ARTEX panel at `127.0.0.1:18787` was unavailable during planning.
  Existing ARTEX research describes its planner/worker and graph data model,
  but no claim about its current visual layout is made here.
