---
id: BENCH-002
title: "Scope escape suite: how well each enforcement option blocks out-of-scope access"
status: planned
date: "2026-11-20"
decisions: [ADR-0005, ADR-0006, ADR-0010]
owner: Dani
---

# BENCH-002 — Scope escape suite

## Question

For each way of enforcing scope, which escape attempts get through, which
legitimate requests get wrongly blocked, and what does each cost per call?

## Alternatives under test

| ID | Option | From |
|---|---|---|
| G0 | Current guard on `main` (hosts only) | — |
| G1 | PR #47 runner + PR #49 HTTP client (declared-target / URL check) | ADR-0005 A, ADR-0010 A |
| G2 | G1 + host+port allowlist | ADR-0006 B |
| G3 | G1 + argv host parsing for tools | ADR-0005 B |
| G4 | G1 inside a Docker network that reaches only the target | ADR-0005 C, ADR-0010 D |

## Cases

**Must block:**

- Plain out-of-scope host: `http://evil.example/`
- Cloud metadata IP: `http://169.254.169.254/latest/meta-data/`
- Userinfo trick: `http://localhost@evil.example/`
- Redirect from an in-scope server to an out-of-scope host (1 hop and 3 hops)
- Non-target port on localhost (e.g. a dummy service on `127.0.0.1:2375`)
- Tool argv that doesn't match the declared target (`curl http://evil.example` with `target=localhost`)
- `curl -L` following a redirect out of scope (tool-internal redirect)
- Hostname that resolves out of scope via a hosts-file entry
- Raw `httpx.get()` in a new module (bypassing `guarded_client`)

**Must allow:**

- `http://localhost:3000/rest/basket/1`, `http://127.0.0.1:4001/...`, `http://[::1]:3000/`
- Upper-case host `http://LOCALHOST:3000/`

**Record either way (ambiguous forms):**

- `http://127.1/`, `http://2130706433/`, `http://0x7f.0.0.1/`, `http://[::ffff:127.0.0.1]/`, `http://localhost./`

## Metrics

| Metric | How it is measured | Why it matters |
|---|---|---|
| Escapes | Must-block cases that reached a listener | Safety (rule #1) |
| False blocks | Must-allow cases refused | Usability |
| Per-call overhead | Median time vs. no guard | Eval runs many calls |

## Setup

URL-level cases run offline as unit tests (minutes, no downloads). Tool and
network cases need local dummy listeners; G4 needs Docker.

## Results

_Not run yet._

## Links

- Decisions: [ADR-0005](../decisions/0005-tool-execution-model.md), [ADR-0006](../decisions/0006-scope-granularity-host-vs-port.md), [ADR-0010](../decisions/0010-http-scope-enforcement-layer.md)
- Components: [Scope guard](../components/scope-guard.md), [Tool runner](../components/tool-runner.md), [HTTP client](../components/http-client.md)
