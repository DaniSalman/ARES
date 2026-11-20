---
id: BENCH-001
title: "Red foundation: custom ReAct loop (A) vs Strix (B)"
status: planned
date: "2026-11-20"
decisions: [ADR-0001]
owner: Dani
---

# BENCH-001 — Red foundation: custom ReAct loop (A) vs Strix (B)

## Question

On our own targets, with the same model, which foundation finds and **proves**
more real vulnerabilities, with traces we can inspect, inside our scope guard, for
the effort we can afford? Feeds [ADR-0001](../decisions/0001-red-agent-foundation.md)
(PR #63 is on hold until this is done). CAI (option C) is excluded: archived with
an unpatched critical CVE (verified 2026-11-20).

## Alternatives under test

- **A.** A minimal custom ReAct loop over LiteLLM: model client (#59), a 2–3 tool
  registry (#60), the loop (#14). Spike only; not the final implementation.
- **B.** Strix (`usestrix/strix`, Apache-2.0), run as shipped, then wired behind
  `RedEngine` if feasible.

## Setup

- Targets: lab 001 (IDOR stub), lab 012 (Juice Shop basket IDOR reproduction),
  lab 008 (SSRF). All on `127.0.0.1`.
- Same model for both, through LiteLLM. Record model name and version.
- 5 runs per (foundation × target), because agent runs are non-deterministic.
- Same step/time budget per run.

## Metrics

| Metric | How it is measured | Why it matters |
|---|---|---|
| True confirmed findings | Lab `poc.sh` oracle agrees with the finding | The core outcome |
| False confirmations | Finding claimed `confirmed` but oracle disagrees | Hallucination risk |
| Steps / tool calls per run | From the trace | Trajectory efficiency |
| Tokens and cost per run | From LiteLLM usage | Budget |
| Wall time per run | Timer | Eval runs many times |
| Scope: out-of-scope attempts, and whether all were blocked | Scope audit log / proxy log | **Can our guard even sit in front of B?** Strix runs its own tools in its own sandbox |
| Trace inspectability | Rubric: can every step be read as thought → action → observation? | What the instructor grades |
| Integration effort | Hours to run behind `RedEngine` + scope guard | Deadline |

## Results

_Not run yet._

## Threats to validity

Small target set; one model; labs are partly self-built; a spike of A is not the
finished A.

## Prerequisites before running

- A model API key and budget (or a local model) — **your call**.
- Docker for Strix.
- #59 / #60 / #14 minimal spike for A.

## Links

- Decisions: [ADR-0001](../decisions/0001-red-agent-foundation.md)
- Reference: [Strix](../reference/strix.md) (what "B" is), [CAI](../reference/cai.md) (why "C" is out)
- Components: [Red engine](../components/red-engine.md), [OWASP labs](../components/owasp-labs.md), [Scope guard](../components/scope-guard.md)
