# Tasks

## 1. Implement the scope-guarded runner

- [x] 1.1 Add an injectable audit sink to `GuardedRunner` (records each target + allow/deny decision) and verify a unit test sees a recorded decision for both paths
- [x] 1.2 Implement `GuardedRunner.run` to scope-check first, then execute `argv` with `subprocess.run(shell=False)`, capturing stdout/stderr/returncode; verify an in-scope `echo`-style command returns its output
- [x] 1.3 Enforce the timeout and translate `subprocess.TimeoutExpired`; verify a sleep-style command exceeding a short timeout is terminated and reported
- [x] 1.4 Truncate captured stdout/stderr to `MAX_OUTPUT`; verify a large-output command is bounded

## 2. Tests for the scope boundary

- [x] 2.1 Verify an out-of-scope target raises `ScopeError` and spawns NO process (assert via a sentinel that the command never ran)
- [x] 2.2 Verify an in-scope target executes and the audit record contains the allow decision
- [x] 2.3 Run `ruff check .` and `pytest` and verify both are green

## Workflow follow-up

- Open a PR linking the backlog task with `Closes #N` once the backlog is seeded.
- Archive the change (`/opsx:archive`) after review and merge.
