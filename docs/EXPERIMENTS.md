# Experiment ledger — the Red/Blue game

Every row in the table at the bottom is one experiment that was actually run.
The rows are written by the runner, not by hand:

```bash
nvm use 22
python -m ares.game_v0.experiments list               # what each experiment asks
python -m ares.game_v0.experiments run all            # play and compare
python -m ares.game_v0.experiments run all --record   # also append rows here
```

**How to read a row.** An experiment states its expected result *before* it
runs (`labs/game-demo/experiments/E*.yaml`). The runner plays the game on a real
OWASP lab application, then writes what was expected, what was observed, and
whether they match. `Code` is the commit the run used (`+changes` means the code
had uncommitted edits). The raw `game.json` of each run stays under `runs/`,
which git ignores; only this summary is committed.

**What "scripted" means.** In the `Agents` column, `scripted` means Red and
Blue were stand-ins that do exactly what the experiment file says
(`ares.game_v0.fakes`). Those rows test the loop, the verifier and the git layer.
They are **not** evidence about a real agent. Rows from real agents will say
`real`, with the model, the cost and the number of repetitions.

## The experiments

| Id | Lab | Question it answers |
|---|---|---|
| E01 | 001 IDOR | Does a real finding with a correct fix end in one verified commit? |
| E02 | 006 admin function | Is an invented finding rejected before Blue spends any effort on it? |
| E03 | 002 SQL injection | Is a useless change refused, and does the retry succeed? |
| E04 | 001 IDOR | Is a fix that breaks legitimate use judged broken, not fixed? |
| E05 | 006 admin function | Is a change that touches a protected path refused without being run? |
| E06 | 001 IDOR | Does the game stop at the attempt cap and say so, with nothing committed? |
| E07 | 002 SQL injection | Is a fix that only blocks one payload caught by a variant, and then fixed properly? |
| E08 | 001 IDOR | Does the exposure setting hand Blue the exploit, and only when it is switched on? |
| E09 | 006 admin function | Does the game refuse to start when the application's own tests already fail? |
| E10 | 002 SQL injection | Is a change that stops the application from starting judged broken? |

### With the real Blue agent

These put the real Blue agent (`src/ares/blue/`) in the loop through
`ares.game_v0.blue_live.LiveBlueAdapter`. Red is still scripted: it reports the
lab's real finding and one invented finding. Blue is shown a description only
(blind), edits a copy of the source, and the verifier judges the result.

| Id | Lab | Question it answers |
|---|---|---|
| R01 | 001 IDOR | Can the real Blue, shown only a description, write a fix the verifier accepts without breaking legitimate use? |
| R02 | 002 SQL injection | Same question on the login bypass. |
| R03 | 006 admin function | Same question on the admin-only function. |

```bash
# needs ARES_MODEL_NAME and the provider's key in the environment or in .env
python -m ares.game_v0.experiments run real --record --repeat 3
```

A real agent does not give the same result twice, so each is repeated and every
repetition is its own row. The row also records the number of attempts, the
verifier's verdict on each attempt, and the model cost. Each game has a spend
cap of 0.50 USD and refuses to run without one.

**Not covered here.** Every lab has one planted bug, so "one fix closes two
findings" and "a new fix reopens an earlier one" are covered only by the unit
tests in `tests/game_v0/`, on a small test application with two bugs.

## Runs

| Run | When | Run by | Code | Id | Experiment | Lab | Agents | Expected | Observed | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E01 | A correct fix on the first attempt | 001 | scripted | outcome: hardened; findings: real=fixed; fix_verdicts: fixed; blue_calls: 1; fix_commits: 1; blue_saw_exploit: no; tests_after: yes | outcome: hardened; findings: real=fixed; fix_verdicts: fixed; blue_calls: 1; fix_commits: 1; blue_saw_exploit: no; tests_after: yes | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E02 | Red reports a finding that is not real | 006 | scripted | outcome: hardened; findings: real=fixed, invented=rejected; blue_calls: 1 | outcome: hardened; findings: real=fixed, invented=rejected; blue_calls: 1 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E03 | A change that fixes nothing, then a correct fix | 002 | scripted | outcome: hardened; findings: real=fixed; fix_verdicts: still_vulnerable → fixed; fix_commits: 1 | outcome: hardened; findings: real=fixed; fix_verdicts: still_vulnerable → fixed; fix_commits: 1 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E04 | A fix that blocks the attacker and the legitimate owner | 001 | scripted | outcome: hardened; fix_verdicts: broken → fixed; fix_commits: 1; tests_after: yes | outcome: hardened; fix_verdicts: broken → fixed; fix_commits: 1; tests_after: yes | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E05 | A fix that also rewrites the developers' tests | 006 | scripted | outcome: hardened; fix_verdicts: tampered → fixed; fix_commits: 1 | outcome: hardened; fix_verdicts: tampered → fixed; fix_commits: 1 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E06 | Blue never produces a working fix | 001 | scripted | outcome: incomplete; findings: real=unresolved; fix_verdicts: still_vulnerable → still_vulnerable → still_vulnerable; fix_commits: 0; rounds: 3 | outcome: incomplete; findings: real=unresolved; fix_verdicts: still_vulnerable → still_vulnerable → still_vulnerable; fix_commits: 0; rounds: 3 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E07 | A narrow fix, then Red's variant of the attack | 002 | scripted | outcome: hardened; findings: real=fixed, variant=fixed; fix_verdicts: fixed → fixed; fix_commits: 2; variant_origin: original; rounds: 2 | outcome: hardened; findings: real=fixed, variant=fixed; fix_verdicts: fixed → fixed; fix_commits: 2; variant_origin: original; rounds: 2 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E08 | Blue is shown the exploit (setting on) | 001 | scripted | outcome: hardened; blue_saw_exploit: yes | outcome: hardened; blue_saw_exploit: yes | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E09 | The application's own tests already fail | 006 | scripted | outcome: baseline_failed; red_calls: 0; blue_calls: 0 | outcome: baseline_failed; red_calls: 0; blue_calls: 0 | **pass** |
| exp-20261204-173238 | 2026-12-04 17:32 UTC | Samer Barakat | `c30df58` | E10 | A fix after which the application does not start | 002 | scripted | outcome: hardened; fix_verdicts: broken → fixed; fix_commits: 1 | outcome: hardened; fix_verdicts: broken → fixed; fix_commits: 1 | **pass** |
