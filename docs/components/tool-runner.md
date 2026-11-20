---
component: "Tool runner"
code: [src/ares/tooling/runner.py, tests/test_tool_runner.py]
owner: Dani
status: in-review
---

# Tool runner (`GuardedRunner`)

## What it is

The only place ARES runs an external program against a target. On `main` it
checks scope and then raises "not implemented"; PR #47 adds the real execution.

## Where it lives

PR #47 (open, unreviewed) · Issues #8, #10.

## Decisions that shape it

- [ADR-0005 — how tools are executed and contained](../decisions/0005-tool-execution-model.md)
- [ADR-0006 — hosts only, or host + port?](../decisions/0006-scope-granularity-host-vs-port.md)

## Depends on / used by

- Depends on: [Scope guard](scope-guard.md)
- Used by: [Red engine](red-engine.md) tools, [Eval harness](eval-harness.md) (to run lab `poc.sh` scripts)

## Open questions

- Ibrahim's OpenSpec change `add-seeded-vuln-runner` also writes this method's body, which overlaps with PR #47.
