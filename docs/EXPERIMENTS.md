# Experiment ledger — the Red/Blue game

Every row in the table at the bottom is one experiment that was actually run.
The rows are written by the runner, not by hand:

```bash
nvm use 22
python -m ares.game.experiments list               # what each experiment asks
python -m ares.game.experiments run all            # play and compare
python -m ares.game.experiments run all --record   # also append rows here
```

**How to read a row.** An experiment states its expected result *before* it
runs (`labs/game-demo/experiments/E*.yaml`). The runner plays the game on a real
OWASP lab application, then writes what was expected, what was observed, and
whether they match. `Code` is the commit the run used (`+changes` means the code
had uncommitted edits). The raw `game.json` of each run stays under `runs/`,
which git ignores; only this summary is committed.

**What "scripted" means.** In the `Agents` column, `scripted` means Red and
Blue were stand-ins that do exactly what the experiment file says
(`ares.game.fakes`). Those rows test the loop, the verifier and the git layer.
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

**Not covered here.** Every lab has one planted bug, so "one fix closes two
findings" and "a new fix reopens an earlier one" are covered only by the unit
tests in `tests/game/`, on a small test application with two bugs.

## Runs

| Run | When | Run by | Code | Id | Experiment | Lab | Agents | Expected | Observed | Result |
|---|---|---|---|---|---|---|---|---|---|---|
