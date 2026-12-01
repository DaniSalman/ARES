---
component: "OWASP labs"
code: [labs/owasp/manifest.yaml, labs/owasp/README.md]
owner: Ibrahim
status: on-main
---

# OWASP labs (12 small vulnerable apps)

## What it is

Ibrahim's labs. Each has a vulnerable `src/`, a patched `fixed/`, and a `poc.sh`
that proves the bug and checks the fix. They bind to `127.0.0.1:40NN`. Includes
IDOR (labs 001 and 012) and SSRF (lab 008).

## Where it lives

`labs/owasp/` on `main` (PR #56, merged 2026-11-16) · Issues #51–#55.

## Decisions that shape it

- [ADR-0007 — which practice target(s)](../decisions/0007-v1-practice-target.md)
- [ADR-0009 — ground truth](../decisions/0009-ground-truth-source.md)

## Depends on / used by

- Used by: [Red engine](red-engine.md) (development targets), [Blue agent](blue-agent.md), [Eval harness](eval-harness.md)
