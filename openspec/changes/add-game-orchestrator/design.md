# Design notes — add-game-orchestrator

The reasons behind these choices, with the alternatives, are in
`docs/decisions/0020-game-orchestration-and-git-layer.md`. This file is the "how".

## Package layout

```
src/ares/game_v0/
  __main__.py      python -m ares.game_v0 --config <game.yaml> [--publish]
  config.py        GameConfig (pydantic): target start command, health url,
                   test command, protected paths, caps
  models.py        GameFinding, Exploit, Turn, Round, GameLog, verdict enums
  adapters.py      RedAdapter / BlueAdapter protocols, RemediationRequest
  fakes.py         FakeRed / FakeBlue with modes
  verifier.py      Verifier (target lifecycle, health, tests, replay, tamper)
  gitlayer.py      GitLayer (branch, apply, commit, discard, tests commit, PR)
  orchestrator.py  Game (the loop)
  log.py           write game.json after every turn
tests/game_v0/        one test file per module
labs/game-demo/    game.yaml files + exploits built from labs/owasp fixtures
```

## The loop

```
baseline (start, health, developers' tests)        -> else baseline_failed
explore -> admit each finding                       -> none admitted: nothing_found
repeat:
  for each open finding:
      diff = blue.remediate(blind task)
      verdict = verifier.check_fix(diff)
      fixed -> one commit        otherwise -> discard, attempts += 1
      attempts == max -> unresolved
  if anything was fixed this round: red.bypass(those) -> admit variants
  if no open finding: final sweep (explore, at most max_sweeps)
      nothing new -> hardened
  max_rounds or spend cap -> capped
end: regression-test commit, optional draft PR
```

## Red's three moves and what each costs

| Move | Who runs it | Model cost | When |
|------|-------------|-----------|------|
| Replay saved exploits | Verifier | none | every fix check |
| Bypass (variants of a fixed finding) | Red adapter | small | after a round with a kept fix |
| Full exploration | Red adapter | large | start, and when no finding is open |

Observed on the Red branch (a7fd07a): `RedEngine.run(target, objective)` is a
full exploration and `confirm.replay` is a replay. Neither ARES's own Red nor
ARTEX exposes a bypass move today. The adapter therefore allows `bypass` to
return nothing; the game is still valid, only weaker. An adapter for ARES's own
Red can build a bypass without changing the Red agent, by calling `run` with a
small `max_steps` and a `briefing` that names the patched component. That is
untested and out of scope here. The loop rules are in
`docs/decisions/0021-game-loop-rules.md`.

## Exploit format

An exploit is an executable file with a contract taken from the existing
`labs/owasp/*/poc.sh` convention: it receives the target base URL in `TARGET`,
exits 0 when the attack succeeded with its side effect, 1 when the target
refused it, and any other code (or a timeout) when it could not tell. The
verifier maps these to succeeded / failed / inconclusive. Exploits live in
`runs/game/<run-id>/exploits/` during the game.

## Blind workspace

The orchestrator copies the tracked files of the game branch tip into a
temporary directory (via `git archive`), so nothing from `runs/` can be in it.
Blue edits that copy and returns a diff. The verifier checks the diff's file
list against the protected paths before applying it; this does not rely on
Blue's own guard.

## Target lifecycle

For v1 the target is a local process started from the configured command on
127.0.0.1, with a free port, killed after each check. A container start command
is a configuration change, not a code change.

## Mapping to the real Blue contract (observed on blue/feat/blue-agent)

`RemediationTask(case_id, workspace, report, exposure, protected_paths, tools,
budget)` -> `RemediationResult(diff, finding_verdict, usage, ...)`. Our
`RemediationRequest` carries the same information, so the real adapter is a
field-by-field translation. `finding_verdict` is logged and never trusted.

## Known limitations

- A fix that removes the feature is caught only by the developers' tests. Blue
  is built not to break features; the tests are the last guard.
- Blue needs to know where the bug is (for example, the route
  `/api/documents/:id`). A finding has a field for that, `component`, but the
  Red agent currently leaves it empty. The fake Red fills it in. An adapter for
  the real Red will have to fill it in itself, by taking the URL path that the
  exploit attacks.
- One finding per Blue turn is simple and gives one commit per fix, but is
  slower than batching.

## Assumptions based on the current state of the code

The adapter contracts are written against what the Red agent code (commit
a7fd07a) and the Blue agent code (commit 019fb2f) expose today. Neither is on
`main` yet. If those interfaces change before they merge, only the adapters
need to change. The change stays a draft until the contracts are reviewed.
