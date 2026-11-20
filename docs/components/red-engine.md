---
component: "Red engine"
code: [src/ares/red/engine.py]
owner: Dani
status: planned
---

# Red engine

## What it is

The Red agent: a loop that reasons, calls scope-guarded tools, and emits findings
with a replayable proof. It is written against the `RedEngine` interface so the
foundation can change.

## Where it lives

Interface on `main`; implementation not started. Issues #11–#16, #57–#61.

## Decisions that shape it

- [ADR-0001 — Red-agent foundation](../decisions/0001-red-agent-foundation.md) (PR #63 on hold; [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md) planned; ADR-0005 raises Strix's relevance)
- [ADR-0005 — interface: full shell in a network-isolated container](../decisions/0005-tool-execution-model.md) *(accepted)* — the agent drives one `run_command` inside a container that reaches only the target, with command+rationale logging and a filtered scored trajectory

## Depends on / used by

- Depends on: [Tool runner](tool-runner.md), [HTTP client](http-client.md), [Findings schema](findings-schema.md)
- Used by: [Blue agent](blue-agent.md) (reads its trace), [Eval harness](eval-harness.md)

## Open questions

- Model choice (#59), tool set (#60), trace format (#61). Each needs a decision record before it is built.
