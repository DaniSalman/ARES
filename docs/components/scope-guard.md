---
component: "Scope guard"
code: [src/ares/scope/allowlist.py, src/ares/scope/guard.py, tests/test_scope_guard.py]
owner: Dani
status: on-main
---

# Scope guard

## What it is

The allowlist of authorized targets and the check every target access goes
through. Default-deny: anything not listed raises `ScopeError`. This is rule #1
of the project ([Rules of Engagement](../RULES_OF_ENGAGEMENT.md)).

## Where it lives

On `main` since the initial setup. Issues #6, #7.

## Decisions that shape it

- [ADR-0006 — hosts only, or host + port?](../decisions/0006-scope-granularity-host-vs-port.md) (open gap: any port on localhost is allowed today)
- [ADR-0010 — where HTTP scope is enforced](../decisions/0010-http-scope-enforcement-layer.md)
- [ADR-0005 — how tools are executed and contained](../decisions/0005-tool-execution-model.md)
- *Not yet recorded:* hostnames are matched exactly and never resolved through DNS (protects against DNS rebinding); the default allowlist is `localhost`, `127.0.0.1`, `::1`, `juice-shop.local`.

## Depends on / used by

- Used by: [Tool runner](tool-runner.md), [HTTP client](http-client.md), [Juice Shop target](juice-shop-target.md)

## Open questions

- Payload URLs inside SSRF requests are not checked (#62).
