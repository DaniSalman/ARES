---
id: ADR-0021
title: "Rules of the game loop: one finding per turn, Red's three moves, when to explore, when to stop"
status: proposed
date: "2026-12-04"
deciders: [Samer]
area: [orchestrator, red, blue, eval]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0021 — Rules of the game loop

ADR-0011 (Red branch) decided that ARES is an iterative loop in which Red
re-attacks the hardened system each round. It did not say how. BENCH-006 lists
the cost of open-ended exploration in every cycle as an open question. ADR-0020
decided that plain code drives the loop. This record decides the rules that code
follows. OpenSpec change: `openspec/changes/add-game-orchestrator/`.

Status is **proposed**.

## The loop in one view

```
baseline -> explore -> admit findings
repeat:
    Blue fixes open findings, one at a time; each fix is verified
    Red tries to bypass the fixes kept in this round
    if nothing is open: explore once more (final sweep)
until hardened, capped, or nothing was ever found
```

## DP1 — How many findings does Blue get per turn

| Option | For | Against |
|---|---|---|
| **A. One finding per turn** (chosen) | One diff, one verdict, one commit: when a check fails we know which fix caused it; a bad fix is discarded without losing the good ones; matches the Blue contract, which takes one report per task | More Blue calls and more verifier runs |
| B. All open findings in one turn | Fewer calls | One failing check rejects the whole batch and does not say which fix was at fault; one large commit |

**Decision: A.** Being able to tie each verdict to one change is worth more
than speed, for review and for measurement.

Considered and deferred: grouping findings that share a root cause into one
repair unit, so Blue writes one general fix. Choosing the groups needs judgment
about the code, which is work for the future planner (ADR-0020 DP1). Version 1
gets most of the benefit without it through the next rule.

**Incidental fixes.** After every kept fix, the verifier replays the exploits of
all other open findings. Any that now fail are closed as `fixed_incidentally`,
credited to that commit, and never sent to Blue. One general fix can therefore
close several findings in one turn.

**Retry with diagnostics.** When a diff is not kept, Blue's next attempt on that
finding receives the verdict and the name of the check that failed (for example
"developers' tests failed", "the reported vulnerability is still exploitable").
It never receives the exploit.

## DP2 — How Red re-attacks after a fix

Red has three possible moves, with very different costs:

| Move | Who runs it | Model cost |
|---|---|---|
| Replay the saved exploits | the verifier (plain code) | none |
| Bypass: try variants of an exploit that a fix now blocks | Red | small, narrow |
| Full exploration of the whole target | Red | large (about 35M tokens per run in BENCH-006) |

| Option | For | Against |
|---|---|---|
| A. Replay only | Free | A fix that blocks one payload but not the flaw passes |
| B. Full exploration every round (the literal reading of ADR-0011) | Finds variants and new bugs | Full price every round; a round has no predictable end |
| **C. Replay on every fix check, bypass after a round with a kept fix, full exploration only at the start and when nothing is open** (chosen) | Each move is used where it is cheapest and sufficient | Needs a bypass move, which neither Red has today |

**Decision: C.** Until a Red offers a bypass move, that step returns nothing and
the game degrades to A plus a final sweep, which is still a valid game.

## DP3 — Bypass once per round or once per fix

| Option | For | Against |
|---|---|---|
| **A. Once per round, given all fixes kept in that round** (chosen) | Red attacks the code as it stands at the end of the round, which is the state that would be merged; one Red call per round | A weak fix is found later than it could be |
| B. Right after each kept fix | Earliest detection | A variant found mid-round may be closed by a later fix in the same round, so the call is wasted; one Red call per fix |

**Decision: A.** Attribution is not lost: every exploit Red returns names the
finding it is a variant of.

## DP4 — When to run a full exploration

**Decision:** at the start, and again only when no finding is open, at most
`max_sweeps` times (default 1). Never while known work remains. A final sweep
that admits nothing new ends the game as `hardened`.

Rejected: exploring on a fixed schedule (every N rounds). It spends the largest
cost while cheaper known work is still pending.

## DP6 — What Blue is shown

| Option | For | Against |
|---|---|---|
| **A. Blind: class, component, description; no exploit** (default) | Blue cannot fit a fix to one payload | Blue has less to locate the bug with |
| B. Shown a sanitized known exploit (the loop design guide's D12) | Likely a higher fix rate | The guard against payload-specific fixes must then come from hidden variants |

**Decision: a setting, `blue_exposure`, default `blind`.** The two modes must
not be mixed inside one comparison. Which one is the product default is open.

## DP7 — Was a new finding caused by a patch

A finding admitted after at least one fix was kept is also replayed against the
base commit. If it succeeds there it is labelled `original` (it was always
present); if it fails there it is labelled `introduced` (a patch caused it).
Version 1 only records the label; it does not reject the patch for it.

## DP5 — When the game stops

Exactly one outcome: `hardened` (every admitted finding fixed and the final
sweep found nothing new), `incomplete` (ended with unresolved findings), `capped`
(`max_rounds` or the spend cap reached), `baseline_failed` (the target was
unhealthy or its tests failed before the game), `nothing_found`. A finding that
fails `max_attempts_per_finding` times (default 3) becomes `unresolved` and is
not retried, so one hard finding cannot hold the game open.

## Consequences

- The game is slower than a batched design.
- `hardened` means "Red found nothing more within its budget", not "secure".
- The value of the bypass step depends on a Red move that does not exist yet.
  For ARES's own Red it can be built in the adapter (a short `run` with a
  briefing that names the patched component) without changing the agent.

## How we will know this was right

With fake agents: the "fixes the original but not the variant" case is caught
by C and missed by A. On targets with known answers: rounds to reach `hardened`,
Red calls per game, and cost per fixed finding, compared against option B on
the same target once a real Red is connected.
