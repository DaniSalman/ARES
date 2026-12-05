---
id: ADR-0020
title: "The Red/Blue game: a code-driven loop, an independent verifier, and a deterministic git layer"
status: proposed
date: "2026-12-04"
deciders: [Samer]
area: [orchestrator, ci, eval]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0020 — Game orchestration, verifier and git layer

> Numbering: `main` holds ADR-0001 to 0003. The Red branch holds 0004 to 0019 and
> the Blue branch has its own 0004. This record takes 0020 so it collides with
> neither when the branches merge. It builds on ADR-0011 (Red branch), which
> decided that ARES is an iterative loop but named no owner and no mechanism.

Status is **proposed**: written by the orchestrator owner, not yet reviewed by
the Red and Blue owners. OpenSpec change: `openspec/changes/add-game-orchestrator/`.

## Decision point

How do the Red agent and the Blue agent play the iterative game, who decides
that a finding or a fix is real, and how does the result reach a developer?
Four separate choices (DP1 to DP4).

## DP1 — Who drives the loop

| Option | For | Against |
|---|---|---|
| **A. Plain code state machine** (chosen) | Always ends; same inputs, same path; unit-testable with fake agents at zero cost | Cannot improvise a new kind of move |
| B. An LLM "manager" agent that calls Red and Blue as tools | Flexible | Can loop forever or skip a check; every run costs tokens; needs its own evaluation |
| C. Red and Blue message each other directly | Least code | No neutral party; Blue stops being blind; nobody enforces stop rules |

**Decision: A.** Plain code executes every action and enforces every rule.
Agents are reached through two adapters, so the choice of Red (ARES's own or
ARTEX) stays open.

The rule that picks the next action is a replaceable part. Version 1 uses the
fixed rules of ADR-0021. A later version may let a language model *propose* the
next action (which findings to group, what to try after a failure), with this
same code still checking and executing it. That is the "LLM loop planner plus
execution controller" split in the loop design guide of 2026-12-04; in its
terms, this orchestrator is the execution controller and the verifier (DP2) is
the protected validation runner. The fixed-rule version is also the baseline
that guide needs in order to measure what a planner adds.

Naming: `src/ares/app/orchestrator.py` on `main` is the operator console (chat
and a scripted demo replay; its engines raise "real loop deferred"). The game
loop of this record lives in `src/ares/game/` and is a different thing.

## DP2 — Who decides a finding or a fix is real

| Option | For | Against |
|---|---|---|
| **A. A separate verifier that executes things, no LLM** (chosen) | Satisfies rule #2; neither agent grades itself; can itself be validated with known-good and known-bad fixes | Needs a runnable exploit per finding |
| B. Trust Red's own "confirmed" and Blue's own "fixed" | No extra code | On the Red branch the agent's own findings were held by the confirmer, and all 19 ARTEX crAPI findings are `unverified` (BENCH-006) |
| C. An LLM judge reads the diff | Works without an exploit | Forbidden as sole evidence by rule #2 |

**Decision: A.** Two rules follow. An exploit must succeed on the unpatched
target before it is admitted; otherwise a broken exploit would later be counted
as a fix. A fix verdict separates `fixed` from `broken` (the app is down or the
developers' tests fail) and from `tampered` (the diff touched tests or CI).

## DP3 — Is the GitHub part an LLM agent

| Option | For | Against |
|---|---|---|
| **A. Deterministic code** (chosen) | See below | Pull-request prose is templated, not written |
| B. An LLM agent with git and GitHub tools | Could write nicer messages | See below |

Every operation is fully determined by the game state:

| Operation | Inputs | A choice to make? |
|---|---|---|
| Create the game branch | starting commit, run id | no |
| Commit a fix | the verified diff, finding id, round | no |
| Add regression tests | exploits of fixed findings | no |
| Open the pull request | branch names, game log | no |

**Decision: A**, for three reasons, strongest first.

1. **Safety.** Option B puts a repository write credential in the hands of a
   model that reads text produced by the target, by Red and by Blue. That is a
   prompt-injection path to pushing arbitrary code. Code cannot be persuaded.
   This is the same principle as the scope allowlist: enforce in code, not in a
   prompt.
2. **No decision, no value.** With nothing to decide, a model adds only cost,
   latency and random failure at the last step.
3. **Testability.** Option A is covered by ordinary tests in a temporary
   repository. Option B would need its own evaluation.

**How we would test this claim if challenged:** build option B, run both on the
same 20 recorded games, compare success rate, cost and time. Not built, because
the expected result (A: every run succeeds at zero cost) does not justify it.

A single model call that turns the game log into a readable summary for the pull
request body is compatible with A, since it has no tools. It is not in v1.

## DP4 — How the result is delivered

| Option | For | Against |
|---|---|---|
| **A. Game branch, one commit per fix, one draft PR into the starting branch** (chosen) | See below | One PR can be large |
| B. Patch files or artifacts outside git | No branch | No history; we would write our own apply and rollback |
| C. Commit straight to the developer's branch | Simplest | No human gate; a bad game pollutes real work |
| D. One PR per finding | Small reviews | Many PRs that conflict; the verifier would need to test combinations |

**Decision: A.**

- A fix is a code change, and a commit is the unit built for that: diff,
  revertible, bisectable.
- The verifier tests an exact commit id, so every verdict is reproducible.
- A branch isolates the game. A failed game is one deleted branch.
- A pull request is the approval gate teams already have. Model-written security
  patches do not merge without a human.
- The exploits stay outside the branch during the game, so Blue cannot fit a fix
  to a payload. They arrive in the last commit as regression tests, and from
  then on normal CI replays them with no model.

Publishing reuses `PullRequestPublisher` in `src/ares/app/pull_requests.py`,
which is already plain git and `gh` code with no model in it; this change does
not write a second publisher.

The game is started by hand (`workflow_dispatch`), never by a push or pull
request event: a game costs money, and a workflow that holds secrets and runs on
unreviewed code is a known attack path.

## Consequences

- The loop cannot invent a new kind of move; adding one is a code change.
- Every finding needs a runnable exploit. A finding without one never reaches
  Blue.
- A fix that removes the feature is caught only by the developers' tests.
- Red has three moves at three prices: replay (free, every check), bypass (after
  a kept fix), full exploration (start and final sweep). Neither Red exposes a
  bypass move today; until one does, that step returns nothing.
- Raw findings and the game log stay out of git (`runs/` is ignored), because
  findings can carry credentials and unfixed exploit details.

## How we will know this was right

Measured from `game.json` on targets with known answers (`labs/owasp`): zero
false `fixed` on known-bad fixes; every game ends; the starting branch never
moves; found and fixed counts against the known total; developers' tests pass
after the game.
