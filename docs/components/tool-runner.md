---
component: "Tool runner"
code: [src/ares/tooling/runner.py, tests/test_tool_runner.py]
owner: Dani
status: in-review
---

# Tool runner (`GuardedRunner`)

## What it is

A host-side runner that executes an external program and scope-checks the
declared target first. On `main` it checks scope and then raises "not
implemented"; PR #47 adds the real execution.

**Role narrowed by [ADR-0005](../decisions/0005-tool-execution-model.md):** the
Red agent's own tools run inside a network-isolated container, not through this
host runner. This runner remains useful for the **eval harness** running lab
`poc.sh` scripts locally. So PR #47 is interim infrastructure, not the Red
agent's interface — don't merge it as "the" tool runner without that caveat.

## Where it lives

PR #47 (open, unreviewed) · Issues #8, #10.

## Decisions that shape it

- [ADR-0005 — Red agent's interface (shell in a container)](../decisions/0005-tool-execution-model.md) — narrows this runner to the eval path
- [ADR-0006 — hosts only, or host + port?](../decisions/0006-scope-granularity-host-vs-port.md)

## Depends on / used by

- Depends on: [Scope guard](scope-guard.md)
- Used by: [Red engine](red-engine.md) tools, [Eval harness](eval-harness.md) (to run lab `poc.sh` scripts)

## Open questions

- Ibrahim's OpenSpec change `add-seeded-vuln-runner` also writes this method's body, which overlaps with PR #47.
