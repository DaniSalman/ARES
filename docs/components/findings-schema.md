---
component: "Findings schema"
code: [src/ares/findings.py, tests/test_findings.py]
owner: Dani
status: on-main
---

# Findings schema

## What it is

The Pydantic `Finding` and `ProofOfConcept` models and the verdict taxonomy
(`confirmed` / `needs_validation` / `rejected`). It enforces rule #2: no PoC, no
`confirmed`. This is the contract between Red and Blue.

## Where it lives

On `main`. Planned change: a structured, replayable PoC plus `replay()` (#57),
proposed to Ibrahim on #50.

## Decisions that shape it

- [ADR-0009 — ground truth](../decisions/0009-ground-truth-source.md)
- *Not yet recorded:* the PoC format itself (#57). It needs its own decision record once Ibrahim responds.

## Depends on / used by

- Used by: [Red engine](red-engine.md), [Blue agent](blue-agent.md), [Eval harness](eval-harness.md)
