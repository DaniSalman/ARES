# Proposal

## Why

ARES's Red agent must execute real external security tools, but nothing may ever
run against a host outside the authorized allowlist. We need a single, tested
execution path that enforces scope *before* any process starts, so no other code
can shell out to a target and bypass the guard. This is Iteration 0 enablement
and unblocks all tool wrappers (nmap, HTTP probe) and the Red loop.

## What Changes

- Make `GuardedRunner.run` actually execute an external command via a subprocess,
  but only after the target passes the scope guard — and refuse (raise
  `ScopeError`) *before* spawning anything when the target is out of scope.
- Capture stdout/stderr/return code/duration into the existing `ToolResult`, with
  a timeout and a hard cap on captured output size.
- Treat captured tool output strictly as data (never interpreted or executed).
- Record every scope decision (allowed/denied) so runs are auditable.
- Add tests covering: in-scope execution succeeds, out-of-scope is refused before
  spawn, timeout handling, and output capture.

Out of scope (not this change): the actual nmap / HTTP-probe wrappers (separate
tasks), the Red reasoning loop, and anything touching the Red-agent foundation
(blocked on ADR 0001). This is **v1**.

Scope constraint: this change *strengthens* the structural allowlist
(docs/RULES_OF_ENGAGEMENT.md) — it routes real execution through the guard and
adds no way around it. The allowlist remains the sole authority on targets.

## Capabilities

### New Capabilities
- `tool-execution`: how ARES executes external tools against targets — the
  scope-guarded boundary every command crosses, including refusal, capture,
  timeouts, and audit of scope decisions.

### Modified Capabilities
<!-- none -->

## Impact

- Code: `src/ares/tooling/runner.py` (implements `GuardedRunner.run`),
  `src/ares/scope/guard.py` (consumed, unchanged), `tests/test_tool_runner.py` (new).
- Dependencies: none new (standard-library `subprocess`).
- Systems: no network calls introduced here; the runner only executes local
  commands whose target argument it scope-checks.
