# Tasks — add-game-orchestrator

> Restate authorization + scope at the top of any agent session that picks these
> up (AGENTS.md §8). Nothing here weakens `src/ares/scope/`. The verifier calls
> `ScopeGuard.check` before every action against a target.

## 1. Models, adapters, fakes
- [x] 1.1 `src/ares/game_v0/models.py` and `config.py`: verdict enums, `GameFinding`,
      `Exploit`, `Turn`, `Round`, `GameLog`, `GameConfig` (pydantic), with tests.
- [x] 1.2 `src/ares/game_v0/adapters.py`: `RedAdapter` and `BlueAdapter` protocols
      and `RemediationRequest`.
- [x] 1.3 `src/ares/game_v0/fakes.py`: `FakeRed` (finds all, finds nothing, invents
      a finding, returns a variant) and `FakeBlue` (good fix, no-op fix, breaks
      the app, edits a protected file, fixes original only), with tests.

## 2. Verifier
- [x] 2.1 `src/ares/game_v0/verifier.py`: start/stop a target from `GameConfig`,
      health check, run the developers' test command; scope check first.
      Tests in `tests/game_v0/test_verifier.py` against a tiny fixture app.
- [x] 2.2 Exploit replay with the exit-code contract (0 / 1 / other, timeout)
      and the finding verdict.
- [x] 2.3 Fix verdict in the specified order (tampered, broken, inconclusive,
      still_vulnerable, fixed), including replay of earlier fixed findings.

## 3. Git layer
- [x] 3.1 `src/ares/game_v0/gitlayer.py`: create `ares/game_v0/<run-id>`, blind
      workspace copy, apply diff, commit, discard. Tests use a temporary
      repository and assert the starting branch never moves.
- [x] 3.2 Final regression-test commit under `tests/security/` for fixed
      findings only.

## 4. Orchestrator
- [x] 4.1 `src/ares/game_v0/orchestrator.py` and `log.py`: baseline, admission, the
      round loop, bypass, final sweep, stop conditions, `game.json` after every
      turn.
- [x] 4.2 `tests/game_v0/test_orchestrator.py`: one test per scenario in
      `specs/game-orchestrator/spec.md`, all with fake agents.
- [x] 4.3 `src/ares/game_v0/__main__.py`: `python -m ares.game_v0 --config ...`.

## 5. Ground-truth end-to-end game
- [x] 5.1 `labs/game-demo/`: game configuration and standalone exploits for
      two or three `labs/owasp` fixtures, each with a known-good fix (the lab's
      `fixed/`) and a known-bad fix.
- [x] 5.2 Verifier validation: every known-good fix scores `fixed`, every
      known-bad fix does not. Bar: zero false `fixed`.
- [x] 5.3 Run one full game and record found / fixed / unresolved / rounds /
      regressions against the known answers in `docs/benchmarks/`.

## 6. Publish
- [x] 6.1 Publish step: build the templated body from `game.json` and hand the
      game branch to the existing `PullRequestPublisher`
      (`src/ares/app/pull_requests.py`); off by default.

## 7. Real agent
- [ ] 7.1 `BlueAdapter` implementation over `RemediationTask` /
      `RemediationResult` (needs the Blue branch); one real fix through the loop.

## 8. Workflow and runbook
- [x] 8.1 `.github/workflows/ares-game-v0.yml`: `workflow_dispatch` only, minimal
      permissions, steps call the same command as a local run.
- [x] 8.2 `docs/GAME.md`: how to run a game locally, how to run the workflow
      locally with `act` and what `act` is, how to trigger it on GitHub, how to
      read `game.json`.
