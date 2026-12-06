# Running the Red/Blue game — orchestrator v0

> **Version note.** This is orchestrator **v0** (`src/ares/game_v0/`), the first
> working Red/Blue game loop, kept for the record. The current loop lives in
> `src/ares/game/`; its git layer was ported from this v0 (see the docstring of
> `src/ares/game/gitlayer.py`). Nothing in v0 is imported by the current loop.

> **Authorization and scope.** The game acts only on the targets allowed by
> [RULES_OF_ENGAGEMENT.md](RULES_OF_ENGAGEMENT.md). The verifier checks the
> target address against the allowlist before every action. Everything below
> runs on 127.0.0.1.

Why it is built this way: [ADR-0020](decisions/0020-game-orchestration-and-git-layer.md)
(structure) and [ADR-0021](decisions/0021-game-loop-rules.md) (the rules of the
loop). Latest result: [BENCH-007](benchmarks/BENCH-007-game-loop-on-owasp-labs.md).

## The parts

| Part | File | Job |
|---|---|---|
| Loop | `src/ares/game_v0/orchestrator.py` | Decides whose turn it is and when the game ends. Plain code. |
| Verifier | `src/ares/game_v0/verifier.py` | Starts the app, runs the developers' tests and the exploits, gives every verdict. No model. |
| Git layer | `src/ares/game_v0/gitlayer.py` | Game branch, one commit per verified fix, regression tests at the end. |
| Adapters | `src/ares/game_v0/adapters.py` | The only two doors to the Red and Blue agents. |
| Scripted agents | `src/ares/game_v0/fakes.py` | Stand-ins for Red and Blue, used by tests and the demo. |

This is not `src/ares/app/orchestrator.py`, which is the operator console.

## 1. Run the tests

```bash
source .venv/bin/activate
pytest tests/game_v0 -q
```

## 2. Play the demo games locally

The lab apps need Node 22 or newer.

```bash
nvm use 22
python -m ares.game_v0.labs_demo
```

It plays one game on each of three OWASP labs and prints two tables: whether
the verifier judged known-good and known-bad fixes correctly, and how each game
ended. The agents are scripted, so this shows that the loop, the verifier and
the git layer work. It says nothing about a real agent.

## 2b. Run the experiments and record them

```bash
python -m ares.game_v0.experiments list
python -m ares.game_v0.experiments run all --record
```

Each experiment states its expected result before it runs. `--record` appends
one row per experiment to [EXPERIMENTS.md](EXPERIMENTS.md), the committed
ledger of what was run, on which commit, and whether it matched.

## 3. Read the results

Everything a game writes goes under `runs/game/<run-id>/`, which git ignores.

- `game.json`: the whole game. `outcome` is one of `hardened`, `incomplete`,
  `capped`, `baseline_failed`, `nothing_found`. `findings` lists each finding
  with its status, number of attempts and the commit that fixed it. `turns` is
  every step in order, with the verifier's verdict.
- `exploits/`: the exploits, kept out of the game branch while the game runs.
- `targets/<lab>/`: the target repository of a demo game. Look at what the game
  committed with the `git -C ... log` command the demo prints.

The game branch is named `ares/game_v0/<run-id>`. It holds one commit per kept fix
and a last commit that adds `tests/security/`. To replay the regression tests
against a running application:

```bash
TARGET=http://127.0.0.1:4001 tests/security/run.sh
```

## 4. Run it in GitHub Actions

A GitHub Actions *workflow* is a file under `.github/workflows/` that says:
when this event happens, start a clean Linux machine and run these steps. The
event that starts `ares-game-v0.yml` is `workflow_dispatch`, which means "a person
started it by hand". It never starts on a push or a pull request, because a game
with real agents costs money and uses secrets.

To start it: open the repository on GitHub, go to **Actions**, choose
**ares-game**, press **Run workflow**. Or from a terminal:

```bash
gh workflow run ares-game-v0.yml
```

GitHub only offers a hand-started workflow once its file is on the default
branch (`main`). Until this change is merged, use `act` (next section).

When the run finishes, its page has an **ares-game-logs** download holding the
`game.json` and `summary.json` files.

The workflow has read-only permission. It pushes nothing and opens no pull
request.

## 5. Try the workflow on your own machine with `act`

Testing a workflow normally means: push, wait for GitHub, read the log, fix,
push again. [`act`](https://github.com/nektos/act) removes the wait. It reads
the same workflow file and runs its steps on your machine inside a Docker
container that imitates GitHub's machine.

```bash
gh act -l                                   # list the workflows and jobs act can see
gh act workflow_dispatch -W .github/workflows/ares-game-v0.yml
```

The first run asks which container image to use and downloads it (choose
"Medium"; it is large, so allow a few minutes). Docker must be running.

What a pass in `act` does and does not tell you:

- It does tell you the file is valid and the steps work in a clean machine.
- It does not prove the run on GitHub will be identical. The container image is
  not exactly GitHub's, secrets are not available unless you pass them, and
  `upload-artifact` may be skipped or fail locally. Do one real run on GitHub
  before relying on it.

## 6. Publish a game as a draft pull request

A finished game can be proposed to the branch it started from:

```bash
python -m ares.game_v0.publish --repo PATH --log runs/game/<run-id>/game.json            # plan only
python -m ares.game_v0.publish --repo PATH --log runs/game/<run-id>/game.json --publish  # open it
```

Without `--publish` nothing is pushed: it checks that the game can be published
and prints the title and body it would use. With `--publish` it pushes the game
branch and opens **one draft pull request** from `ares/game_v0/<run-id>` into the
branch the game started from. It never merges; a person reviews and merges.

The body is written by plain code from `game.json`: the outcome, one row per
finding, the application's test results before and after, and any finding still
open (without its attack details). The push and the pull request are done by
the existing `src/ares/app/pull_requests.py`, which requires a clean checkout, a
GitHub `origin`, and a starting branch that has not moved on GitHub since the
game.

The target repository must be on GitHub. The demo games use throwaway local
repositories, so they can be planned but not published. This step has been
tested with a stand-in for GitHub; it has not yet opened a real pull request.

## 7. What is not built yet

- An adapter for the real Red agent. The real Blue agent can play
  (`src/ares/game_v0/blue_live.py`; experiments R01 to R03 in
  [EXPERIMENTS.md](EXPERIMENTS.md)); Red is still scripted in every game.
- A bypass move in Red, a planner that proposes actions, grouping of findings.
