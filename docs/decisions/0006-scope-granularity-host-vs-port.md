---
id: ADR-0006
title: "Scope granularity: allow hosts, or host + port pairs?"
status: proposed
date: "2026-11-20"
deciders: [Dani]
area: [scope]
prs: [47, 49]
issues: [7]
benchmarks: [BENCH-002]
supersedes:
superseded_by:
---

# ADR-0006 — Scope granularity: allow hosts, or host + port pairs?

## Decision point

The allowlist on `main` (`src/ares/scope/allowlist.py`) deliberately **drops
ports**: allowing `localhost` allows *every* port on the machine running ARES.
The Rules of Engagement list Juice Shop on port 3000, and the labs use 4001–4012,
but nothing enforces that. PRs #47 and #49 both inherit this behaviour.

What that means in practice: the Red agent (or an SSRF payload it sends) may
reach any other service on your laptop, such as the Docker Engine API if it's
exposed on TCP, an Ollama server on 11434, a Phoenix trace UI, local databases
or dev servers. None of those are authorized targets.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Hosts only** (current) | `localhost` matches any port | Simple; no port bookkeeping | Your laptop's own services are "in scope"; contradicts the RoE table, which lists ports |
| **B. Host + port pairs** | Entries like `localhost:3000`, `127.0.0.1:4001-4012`; a URL without a port uses the scheme default (80/443) | Matches the RoE exactly; closes the "other local services" gap; small change | Guard and parser change (+ tests); every new lab port needs an allowlist edit |
| **C. Targets on a dedicated Docker network** | Allowlist a private subnet (e.g. `172.30.0.0/24`), not `localhost` | Your machine's services are never in scope; scales to many targets | Needs the Red agent inside Docker too (Docker Desktop on Windows can't route to container IPs from the host); couples to ADR-0005 C |

## Evaluation criteria

1. Nothing outside the RoE is reachable.
2. Matches the written RoE (the grader will compare them).
3. Effort.

## Evidence

- `allowlist.py` on `main`: "Drop a port if present on a bare host[:port] entry".
- `guard.py` on `main` compares only the host extracted from the URL.

## Benchmark needed?

Partly. [BENCH-002](../benchmarks/BENCH-002-scope-escape-suite.md) includes
"reach a non-target port on localhost" cases. The rest is a policy choice.

## Current lean (not a decision)

B: cheap, and it makes the code say what the RoE says.

## Decision

_Not decided._

## Consequences

If B: `docs/RULES_OF_ENGAGEMENT.md` §2, `.env.example` and the default allowlist
must list ports, and the guard's tests gain port cases.

## Links

- Components: [Scope guard](../components/scope-guard.md), [Tool runner](../components/tool-runner.md), [HTTP client](../components/http-client.md)
- Related decisions: [ADR-0005](0005-tool-execution-model.md), [ADR-0010](0010-http-scope-enforcement-layer.md)
- RoE: [RULES_OF_ENGAGEMENT.md](../RULES_OF_ENGAGEMENT.md)
