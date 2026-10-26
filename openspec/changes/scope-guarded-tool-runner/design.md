# Design

## Approach

`GuardedRunner.run(argv, *, target, timeout)` is the single execution chokepoint.
Order of operations (the scope check must be first and unconditional):

1. `self.guard.check(target)` — raises `ScopeError` before anything else. The
   audit record is written for both the allow and the deny path.
2. `subprocess.run(argv, capture_output=True, text=True, timeout=timeout)` with
   `shell=False` (argv is a list; no shell interpolation).
3. On `subprocess.TimeoutExpired`, surface it as a timeout result/exception.
4. Decode stdout/stderr and truncate each to `MAX_OUTPUT` bytes/chars.
5. Return `ToolResult(argv, returncode, stdout, stderr)`.

## Key decisions

- **No shell.** `shell=False` with an argv list avoids shell-injection; callers
  build argv explicitly. Ruff's S603 is acceptable here because this is the one
  audited, scope-guarded place execution is allowed.
- **Audit sink is injectable.** The runner takes an optional callback/list to
  record decisions, so tests can assert on it and the telemetry layer can wire in
  later without changing call sites.
- **Output cap** prevents a noisy tool from exhausting memory; default a few MB.
- **Target vs. argv are separate.** The caller passes the target host explicitly
  (what gets scope-checked); the runner does not try to parse the host out of argv.

## Open questions

- None blocking. Whether the audit sink becomes the OpenTelemetry tracer or stays
  a simple list is deferred to the telemetry task; the injectable seam covers both.
