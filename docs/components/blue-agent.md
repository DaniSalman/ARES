---
component: "Blue agent"
code: [src/ares/blue/agent.py]
owner: Ibrahim
status: planned
---

# Blue agent

## What it is

Reads a confirmed finding and the Red trace, localizes the weakness, drafts a
patch, and re-tests by replaying the PoC.

## Where it lives

Skeleton on `main`. Issues #26–#31 (Ibrahim).

## Decisions that shape it

- [ADR-0007 — which practice target(s)](../decisions/0007-v1-practice-target.md) (how easy is the target to patch and rebuild?)
- [ADR-0009 — ground truth](../decisions/0009-ground-truth-source.md)

## Depends on / used by

- Depends on: [Findings schema](findings-schema.md), [Red engine](red-engine.md) trace, [OWASP labs](owasp-labs.md), [Juice Shop target](juice-shop-target.md)
