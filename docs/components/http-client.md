---
component: "Scope-guarded HTTP client"
code: [src/ares/tooling/http.py, tests/test_http_guard.py]
owner: Dani
status: in-review
---

# Scope-guarded HTTP client

## What it is

An `httpx` client whose every request (and every redirect hop) is scope-checked
before a connection opens. All Red HTTP traffic and PoC replay are meant to use it.

## Where it lives

PR #49 (open, unreviewed) · Issue #9.

## Decisions that shape it

- [ADR-0010 — where HTTP scope is enforced](../decisions/0010-http-scope-enforcement-layer.md)
- [ADR-0006 — hosts only, or host + port?](../decisions/0006-scope-granularity-host-vs-port.md)

## Depends on / used by

- Depends on: [Scope guard](scope-guard.md)
- Used by: [Red engine](red-engine.md) (`http_request` tool), [Findings schema](findings-schema.md) (PoC `replay()`), [Juice Shop target](juice-shop-target.md) (live `/api/Challenges` fetch)
