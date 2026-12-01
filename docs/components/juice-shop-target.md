---
component: "Juice Shop target"
code: [targets/juice-shop/docker-compose.yml, targets/juice-shop/README.md, src/ares/eval/juiceshop.py, tests/test_juiceshop.py]
owner: Dani
status: in-review
---

# OWASP Juice Shop target

## What it is

A pinned, local Docker instance of OWASP Juice Shop, plus a parser for its
`/api/Challenges` ground-truth endpoint.

## Where it lives

PR #48 (open, unreviewed) · Issues #33, #34, #35.

## Decisions that shape it

- [ADR-0007 — which practice target(s)](../decisions/0007-v1-practice-target.md)
- [ADR-0008 — version, safety mode, health check](../decisions/0008-juice-shop-pin-and-runtime-config.md) (health check likely broken; `NODE_ENV=unsafe` enables DoS/RCE challenges)
- [ADR-0009 — ground truth](../decisions/0009-ground-truth-source.md)

## Depends on / used by

- Depends on: [Scope guard](scope-guard.md), [HTTP client](http-client.md) (for the live fetch)
- Used by: [Red engine](red-engine.md), [Blue agent](blue-agent.md), [Eval harness](eval-harness.md)
