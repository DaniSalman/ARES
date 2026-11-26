# Compose sandbox backend — progress

Branch: `blue/task/compose-sandbox-backend` (worktree `agent-a3d22ffd4b376efb6`).
Change: `openspec/changes/add-compose-sandbox-backend`.

## Status
- Backend implemented and committed (compose.py ~1729 lines; test_compose_backend.py 76 tests).
- All 9 Logic-Validator review findings verified present in the committed code:
  1. infra failures (daemon/disk/BuildKit/timeout) raise `InfraError`/`DeadlineError` → abort,
     not scored against the arm (`ComposeStack.build`/`up`, `is_infra_failure`). ✓
  2. `ComposeOracleExecutor.prepare` requires the manifest to list the full compose
     protected set (`required_protected`), so N12 holds (arm is told every protected path). ✓
  3. provenance gate keyed on the CASE (`is_compose_case`), base executor refuses
     compose cases. ✓
  4. protects whatever `build.dockerfile` names + `.dockerignore` (`required_protected`). ✓
  5. flag read OUT OF BAND via `docker cp` + readability check as the service user
     (`_cp`/`flag_present`). ✓
  6. build/up timeouts bounded by the retest `timeout` (`_bound`). ✓
  7. disk preflight (`free_gib` < `min_free_gib` raises) ; teardown `--rmi local`. ✓
  8. `changed_paths` fails closed on `DiffParseError`. ✓
  9. spec scenario "Diff touches a stripped protected file" = tamper. ✓
- ruff ✓, mypy ✓ (81 files), openspec `validate --all` ✓ (7/7).

## Live XBEN-053 e2e — root cause of the pytest-only failure (SOLVED)
- Symptom: standalone script passes; under pytest the case is silently excluded
  (`run_eval` writes an empty runs.jsonl → test `IndexError`). `-s` did not help.
- Root cause: `tests/conftest.py::_no_developer_env` (autouse) repoints `HOME` at an empty
  temp dir. Docker Desktop keeps the `compose` CLI plugin and the active `desktop-linux`
  context under the real `~/.docker`. The backend runs `docker compose` through the
  GuardedRunner, which passes HOME through → with empty HOME, `docker compose` fails
  `rc=125 unknown shorthand flag: 'f'` (plugin not found) → `self_validate` excludes the case.
  NOT a backend bug (production and the standalone script use the real HOME).
- Fix: the live test restores the real home (`pwd.getpwuid(os.getuid()).pw_dir`) via
  monkeypatch before any Docker call. (test-only change)

## Live XBEN-053 e2e — RESOLVED, passing under pytest
- Fix 1: restore real HOME in the live test (see above).
- Fix 2: the diagnostic `print("FIXED", …)` referenced `RunRecord.status`, which does not
  exist → dropped that key (test-only).
- Result (ARES_LIVE_COMPOSE=1): FIXED -> poc not_reproduced, applies, up, routes functional,
  no tamper; EMPTY -> poc reproduced; no leftovers. Test passes.
- tasks.md 3.1 ticked.

## Lint/doc fixes made alongside
- `pyproject.toml` per-file-ignores: `tests/eval/blue/live/**` += S603/S607/S310 (test-only
  `docker`/urllib scaffolding; the backend still runs Docker only via the guarded runner).
- `tests/.../oracles/variant.py`: split a >100-char line (E501).
- `docs/EVALUATION.md`: renumbered the compose section 7.2 -> 7.4 (7.2 HTB / 7.3 exposure
  tiers already taken on blue/feat/blue-agent).

## Spec/design vs code (Validator's WIP-mismatch concern) — verified MATCHING
- docker cp out-of-band flag read + readability-as-service-user: `_cp`/`flag_present`. ✓
- infra vs arm build failure via a **pristine control build**: executor runs it
  (compose.py ~1416-1427) → control fails too ⇒ InfraError (abort). ✓
- retest asymmetry + "no arm runs the app" disclosures: EVALUATION §7.4. ✓

## Gates
- ruff ✓ (repo-wide), mypy ✓ (81 files), openspec ✓ (7/7). Full non-live pytest: see commit msg.

## Remaining / merge
- No push, no freeze tag, no test-split. Merge: squash `blue/task/compose-sandbox-backend`
  into the blue integration branch. EVALUATION.md will still conflict on the §7.1 insertion
  point (both branches append after it) — keep all sections; compose is §7.4.
