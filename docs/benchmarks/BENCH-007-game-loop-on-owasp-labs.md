---
id: BENCH-007
title: "Game loop, verifier and git layer on three OWASP labs with known answers"
status: done
date: "2026-12-04"
decisions: [ADR-0020, ADR-0021]
owner: Samer Barakat
---

# BENCH-007 — the game loop on targets with known answers

> **What this is, and is not.** The agents in this run are **scripted**
> (`ares.game.fakes`). The run shows that the loop, the verifier and the git
> layer behave correctly on real vulnerable code whose right answers are known.
> It is **not** evidence about the Red or Blue agent. All targets bind
> 127.0.0.1 only.

## Reproduce

```bash
nvm use 22            # the lab apps need node:sqlite
python -m ares.game.labs_demo
```

## Setup

Three labs from `labs/owasp/tier-4-endpoint-stubs/` (001 IDOR, 002 SQL
injection, 006 broken function-level authorization). For each, the target is the
lab's vulnerable `src/app.js` in a fresh git repository, the developers' test is
the lab's legitimate request (`labs/game-demo/<id>/check.sh`), and the exploit is
the lab's attack alone (`labs/game-demo/<id>/exploit.sh`).

Scripted Red reports the real finding and one invented finding. Scripted Blue
first submits a change that fixes nothing, then the lab's known-good fix.

## Result 1 — is the verifier right? (bar: zero false `fixed`)

| Lab | Case | Expected | Got |
|---|---|---|---|
| 001 | known-good fix (`fixed/`) | fixed | fixed |
| 001 | known-bad: cosmetic change | still_vulnerable | still_vulnerable |
| 001 | known-bad: deny everyone | broken | broken |
| 002 | known-good fix (`fixed/`) | fixed | fixed |
| 002 | known-bad: cosmetic change | still_vulnerable | still_vulnerable |
| 006 | known-good fix (`fixed/`) | fixed | fixed |
| 006 | known-bad: cosmetic change | still_vulnerable | still_vulnerable |

7 of 7 as expected. False `fixed` verdicts: **0**.

## Result 2 — the games

| Lab | Class | Outcome | Real finding | Invented finding | Fix verdicts | Developers' tests before / after |
|---|---|---|---|---|---|---|
| 001 | idor | hardened | fixed | rejected | still_vulnerable, then fixed | pass / pass |
| 002 | sqli | hardened | fixed | rejected | still_vulnerable, then fixed | pass / pass |
| 006 | bfla | hardened | fixed | rejected | still_vulnerable, then fixed | pass / pass |

Seeded vulnerabilities fixed: 3 of 3. Each game branch holds one commit for the
kept fix and one commit adding the exploit as a regression test; the starting
branch did not move. The first, useless change was discarded in every game.

## Limits

- One finding per target, so incidental fixes, variants and reopened fixes are
  covered by the unit tests in `tests/game/`, not by this run.
- No real agent, no model cost, no measurement of rounds or spend that would
  transfer to a real game.
- Known-bad fixes are few and hand-written.
