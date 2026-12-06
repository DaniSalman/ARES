---
id: ADR-0010
title: "Where outbound HTTP scope is enforced"
status: proposed
date: "2026-11-20"
deciders: [Dani]
area: [scope, tooling]
prs: [49]
issues: [9, 62]
benchmarks: [BENCH-002]
supersedes:
superseded_by:
---

# ADR-0010 — Where outbound HTTP scope is enforced

## What PR #49 does (the option currently on the table)

`src/ares/tooling/http.py` adds `GuardedTransport`, a wrapper around httpx's
transport (the layer that actually opens connections). Before any connection it
runs the scope check on the request URL; out of scope → `ScopeError`, no socket.
`guarded_client()` returns a normal `httpx.Client` built on it.

Because httpx calls the transport for **every** request, including each hop of a
redirect, a 302 from an in-scope server to `evil.example` or to the cloud
metadata IP `169.254.169.254` is blocked too. 5 tests, all with a fake transport
(no real network). Merges cleanly; CI green; not reviewed.

## Decision point

At which layer do we stop the Red agent's HTTP from leaving scope?

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. httpx transport wrapper** (PR #49) | Check inside `handle_request` | Runs for every request and redirect hop; no socket opens for a denied host; small (53 lines); testable offline; passing a custom transport also disables environment proxy settings, so a proxy can't reroute traffic | Only protects code that uses `guarded_client` — a plain `httpx.get()` or `requests` call elsewhere bypasses it; checks the URL text and never sees DNS (by design: hostnames are matched exactly); sync only |
| **B. httpx event hooks** | A request hook runs the check | Slightly less code | Easier to forget or drop; no real gain over A |
| **C. Local egress proxy** with an allowlist (all Red traffic through it) | e.g. a filtering proxy process | Covers every tool, not just Python (curl, nmap); one central log of all traffic | Extra process; tools can ignore proxy settings unless the network forces it; HTTPS handling is fiddly |
| **D. Network-level sandbox** | Red runs in a container whose network reaches only the target | Strongest: nothing else is reachable whatever the code does | Infra; same trade-offs as ADR-0005 C |

### Sub-decisions inside PR #49

| Choice in the PR | Alternative | Note |
|---|---|---|
| httpx | `requests`, `aiohttp` | httpx is already a dependency; clean transport API; sync and async |
| Sync client only | Async too | Add async when the loop needs concurrency |
| Re-check every redirect hop | Check only the first URL | Re-checking is what blocks redirect-based SSRF pivots |
| Check the URL the client requests | Also check URLs *inside* payloads | Payload URLs (SSRF) are a separate gap → #62 |

## Evaluation criteria

1. Nothing out of scope is reachable (including via redirects and URL tricks).
2. No false blocks on legitimate in-scope URLs.
3. Hard to bypass by accident (a teammate's new code).
4. Effort.

## Evidence

- PR #49 diff reviewed; merged with `main` + #47 + #48, all 39 tests pass.
- httpx only applies environment proxies when no custom transport is given.

## Benchmark needed?

**Yes:** [BENCH-002 scope escape suite](../benchmarks/BENCH-002-scope-escape-suite.md)
covers URL tricks (`http://localhost@evil.example`, `http://127.1`,
`http://2130706433`, `[::ffff:127.0.0.1]`, `localhost.`), redirect chains and a
"raw client bypass" case, run against A, C and D.

## Current lean (not a decision)

A, plus a test that fails if any code in `src/ares/` creates a raw HTTP client
outside `tooling/http.py`. Revisit D together with ADR-0005.

## Decision

_Not decided._

## Links

- Components: [HTTP client](../components/http-client.md), [Scope guard](../components/scope-guard.md)
- Related decisions: [ADR-0005 tool execution](0005-tool-execution-model.md), [ADR-0006 host vs port](0006-scope-granularity-host-vs-port.md)
- PR: https://github.com/DaniSalman/ARES/pull/49 · Issues: #9, #62
