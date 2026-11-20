---
id: ADR-0005
title: "How external tools are executed and contained"
status: proposed
date: "2026-11-20"
deciders: [Dani]
area: [scope, tooling, red]
prs: [47]
issues: [8, 10]
benchmarks: [BENCH-002]
supersedes:
superseded_by:
---

# ADR-0005 — How external tools are executed and contained

## What PR #47 does (the option currently on the table)

`GuardedRunner.run(argv, target=..., timeout=...)` is the only place ARES runs an
external program (a lab's `poc.sh`, `curl`, `nmap`…) against a target. In order:

1. Checks the **declared** `target` against the allowlist. Out of scope →
   `ScopeError`, and no process starts (a test proves the launcher is never called).
2. Runs `argv` as a list with `shell=False`, so there's no shell to inject into.
3. Kills it after `timeout` (default 120 s) and returns `timed_out=True`.
4. Caps stdout and stderr at 4 MB each, with a "truncated" marker.
5. Records every allow/deny as a `ScopeDecision` in `runner.audit_log`, plus an
   optional callback (meant to feed the run trace, #61).

It returns `ToolResult(argv, returncode, stdout, stderr, duration_s, timed_out)`.
5 tests. Merges cleanly onto current `main`; CI green; not reviewed.

## Decision point

How much do we trust the declared target? The runner checks the `target=`
argument, not what is actually inside `argv`. A caller that passes
`target="localhost"` with `argv=["curl", "http://evil.example"]` would run.
And the tools themselves run with your user privileges on your laptop.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Host subprocess + declared-target check** (PR #47) | As above | Simple, fast, already tested, no extra infra | Safe only if every wrapper is honest and the model never supplies raw `argv` (planned in #60); tools that follow redirects or resolve DNS themselves (`curl -L`, `nmap`) are not re-checked; tools run with your privileges |
| **B. A + parse hosts out of `argv`** | Per-tool parsers extract hosts and check them too | Catches a mismatch between declared target and argv | Every tool has its own syntax → brittle; gives a false sense of safety; still blind to redirects inside the tool |
| **C. A + run tools in a Docker container whose network only reaches the target** | Tool container and targets share a Docker network with no other egress | Defence in depth: a buggy wrapper or a redirect can't reach anything else; protects your laptop | More infra (tool image, shared network); per-call start-up cost; Docker Desktop networking on Windows; labs currently bind host `127.0.0.1` and would have to move into the network |
| **D. No external tools in v1** | Red uses only Python HTTP through the guarded client (ADR-0010) | One enforcement point; nothing to parse; cross-platform | Weaker "drives real tools" story; lab `poc.sh` scripts are bash and would need this runner anyway for the eval harness |

### Sub-decisions inside PR #47

| Choice in the PR | Alternative | Note |
|---|---|---|
| `shell=False` with an argv list | `shell=True` with a string | `shell=True` invites injection; no real reason to prefer it |
| Timeout 120 s default | Per-tool timeouts | Fine for now; per-tool can be added through the wrapper |
| Output cap 4 MB per stream | Much smaller (e.g. 64 KB) | Separate from what the *model* sees, which #60 truncates again |
| Audit log in memory + callback | Write JSONL directly / OpenTelemetry span | The callback seam lets #61 choose later |
| On timeout, partial output is kept only if Python returns it as text | Decode bytes too | Minor: on some platforms partial output arrives as bytes and is dropped |

## Evaluation criteria

1. Can anything reach an out-of-scope host? (safety)
2. Effort before the deadline.
3. Per-call overhead.
4. Works on the team's Windows laptops.

## Evidence

- PR #47 diff reviewed; all tests pass when merged with current `main` (39 total).
- Whether v1 needs external tools at all depends on ADR-0001 and the tool set in #60.

## Benchmark needed?

**Yes, for safety:** [BENCH-002 scope escape suite](../benchmarks/BENCH-002-scope-escape-suite.md)
runs the same escape attempts through A, B and C and measures what gets blocked
and the per-call cost.

## Current lean (not a decision)

A now (it is a strict improvement over today's stub), with the rule that the model
never supplies raw argv; revisit C if BENCH-002 shows real escapes.

## Decision

_Not decided._

## Consequences

Whatever is chosen, every tool wrapper must go through this runner.

## Links

- Components: [Tool runner](../components/tool-runner.md), [Scope guard](../components/scope-guard.md)
- Related decisions: [ADR-0006 host vs host+port](0006-scope-granularity-host-vs-port.md), [ADR-0010 HTTP enforcement layer](0010-http-scope-enforcement-layer.md), [ADR-0001 Red foundation](0001-red-agent-foundation.md)
- PR: https://github.com/DaniSalman/ARES/pull/47 · Issues: #8, #10
