---
component: "Eval harness"
code: [src/ares/eval/]
owner: unassigned
status: planned
---

# Eval harness

## What it is

Runs seeded vulnerabilities, scores the outcome ("found X/Y, fixed X/Y without
regression") and the trajectory, and compares against a baseline. See
[EVALUATION.md](../EVALUATION.md).

## Where it lives

Issues #36–#43. Ibrahim's OpenSpec change `add-seeded-vuln-runner` (proposal only).

## Decisions that shape it

- [ADR-0009 — ground truth](../decisions/0009-ground-truth-source.md)
- [ADR-0007 — which practice target(s)](../decisions/0007-v1-practice-target.md)
- *Not yet recorded:* the baseline choice (#43), and whether to adopt the RvB paper's TDSR/FDSR/SDR metrics.

## Depends on / used by

- Depends on: [Tool runner](tool-runner.md), [OWASP labs](owasp-labs.md), [Juice Shop target](juice-shop-target.md), [Findings schema](findings-schema.md)
