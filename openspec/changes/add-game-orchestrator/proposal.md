# Add the Red/Blue game orchestrator, an independent verifier, and the git layer

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): this is benign, local work
> for ARES (EECE 503P, AUB). Everything the game executes targets ONLY the hosts
> in `docs/RULES_OF_ENGAGEMENT.md` (default: localhost / 127.0.0.1 / ::1),
> enforced structurally by `src/ares/scope`. This change does NOT weaken, bypass,
> or alter scope semantics, and honours rule #2: a vulnerability is "confirmed"
> only via an executed PoC with an observable side effect.

Owner: Samer Barakat. Decision records:
`docs/decisions/0020-game-orchestration-and-git-layer.md` (structure) and
`docs/decisions/0021-game-loop-rules.md` (the rules of the loop).

## Why

ARES is defined as an iterative adversarial hardening loop (ADR-0011, on the Red
branch), but nothing runs that loop. `ares run-loop` is a stub on every branch.
The Red agent and the Blue agent exist separately, on unmerged branches, with no
code that makes them take turns, no neutral party that decides whether a finding
is real or a fix is real, and no path from "Blue produced a diff" to "a human
can review and merge it".

## What Changes

- **Game orchestrator** (`src/ares/game_v0/`): a turn-based loop driven by plain
  code, not by an LLM. It admits Red's findings, hands each one to Blue blind,
  asks the verifier for a verdict, and stops on a defined condition. It talks to
  the agents only through two small adapters, so any Red (ARES's own, ARTEX) and
  any Blue can be plugged in.
- **Fake agents with modes** (`src/ares/game_v0/fakes.py`): a fake Red and a fake
  Blue that behave in scripted ways (good fix, no fix, breaks the app, fixes the
  original exploit but not its variant, edits a test, invents a finding). They
  make the loop testable with no model cost.
- **Verifier** (`src/ares/game_v0/verifier.py`): deterministic, no LLM, owned by
  neither agent. It starts the target at an exact commit, checks health, runs the
  developers' tests, and replays exploits. It returns the finding verdicts
  (`confirmed` / `needs_validation` / `rejected`) and the fix verdicts (`fixed` /
  `still_vulnerable` / `broken` / `tampered` / `inconclusive`).
- **Git layer** (`src/ares/game_v0/gitlayer.py`): deterministic code, not an LLM
  agent. A game branch `ares/game_v0/<run-id>` cut from the branch the game started
  on, one commit per verified fix, a final commit adding the exploits of fixed
  findings as regression tests, and one draft pull request back to the starting
  branch, with a body generated from the game log.
- **Game log**: `runs/game/<run-id>/game.json` (already git-ignored) records every
  round, verdict, commit id and cost. It is the evidence for evaluation.
- **Ground-truth demo**: one end-to-end game on targets built from the existing
  `labs/owasp/` fixtures (each already has a vulnerable `src/`, a known-good
  `fixed/` and a PoC).
- **Entry point**: `python -m ares.game_v0`. `src/ares/cli.py` is deliberately not
  touched in this change, because both unmerged agent branches edit it.
- **Workflow** (`.github/workflows/ares-game-v0.yml`): manual trigger only
  (`workflow_dispatch`). No existing workflow changes.

## Scope

- **v1, in scope:** everything above, with fake agents, plus one adapter to the
  real Blue contract (`RemediationTask` -> `RemediationResult.diff`) once the Blue
  branch is available.
- **Out of scope (later changes):** an adapter for ARTEX; a real Red "bypass"
  move (neither Red exposes one today); running the target in Docker; a label
  trigger; merging the Red and Blue branches; multi-agent splits (v2).
- **Scope allowlist:** this change adds no tool to the Red agent. The verifier is
  the only new code that sends requests to a target, and it calls
  `ScopeGuard.check` on the target before every start, health check and exploit
  replay, and refuses to run otherwise.
- **LLM-as-judge:** none. Every verdict in this change comes from executed code.

## Impact

- New package `src/ares/game_v0/`, new tests `tests/game_v0/`, new demo assets under
  `labs/game-demo/`, one new workflow file, one ADR.
- No change to `src/ares/scope/`, `src/ares/red/`, `src/ares/blue/`, `cli.py`,
  or existing workflows, so it does not add merge conflicts with the agent
  branches.
