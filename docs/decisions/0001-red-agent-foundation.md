# ADR 0001 — Red-agent foundation

- **Status:** ACCEPTED — Option A (custom ReAct over LiteLLM)
- **Date:** 2026-10-26 (proposed) · 2026-11-21 (accepted, Dani)
- **Deciders:** Dani, Ibrahim, Samer
- **Supersedes:** the project-context assumption that the Red agent is built on CAI
- **Note:** this supersedes the earlier draft ratification on branch
  `red/task/ratify-adr-0001` (PR #63); when the decision vault merges to `main`,
  this is the authoritative version and PR #63 can be closed.

> **Amended 2026-11-22 by [ADR-0014](0014-red-loop-substrate-sdk.md):** the Red loop is
> now built on the **OpenAI Agents SDK** (`openai-agents`) — the maintained MIT upstream
> of CAI's own loop — with our own LiteLLM-backed `Model` injected (tracing disabled). We
> keep ownership of the Agent config, the model seam, the tools, the scope guard and the
> iterative orchestrator; we stop hand-writing the loop plumbing. The rest of this ADR
> **still holds**: CAI is out as a dependency, and Strix is the benchmark baseline, not
> the engine. Only "we write/maintain the loop ourselves + add no agent framework" is
> amended. Evidence: [spikes/sdk-loop/](../../spikes/sdk-loop/).

## Context

The project context ([`../../ARES-project-context.md`](../../ARES-project-context.md),
§4a) specified building the Red agent **on top of CAI (Cybersecurity AI)** by
Alias Robotics (`pip install cai-framework`), to avoid re-implementing the agent
loop and tool-calling layer, and to inherit its ReAct design + OpenTelemetry /
Phoenix tracing.

An automated research review on **2026-10-26** found a blocking problem with that
plan; the load-bearing claims were **re-verified against primary sources on
2026-11-21** (GitHub API + GitHub Advisory DB — see [`../reference/cai.md`](../reference/cai.md)).

## The problem with CAI (verified 2026-11-21)

1. **Archived / unmaintained.** `aliasrobotics/cai` is archived (`archived: true`,
   last push 2026-08-22); read-only, no further fixes.
2. **Unpatched critical CVE.** CVE-2026-25130 (GitHub advisory GHSA-jfpc-wj3m-qw2m,
   **critical**) — command injection in CAI's own `find_file` agent tool,
   `cai-framework ≤ 0.5.10`, **no patched version**. Shipping the graded centerpiece
   of a *security* project on a frozen framework with a known unfixed RCE is
   indefensible to an anti-hype grader.
3. **License is not cleanly OSS** (MIT parts + "research use only" proprietary
   additions); `CAI_LICENSE_OFF=1` only skips the license gate and disables the
   proprietary models — leaving the generic LiteLLM backends we can use directly
   without CAI.

## Options

| Option | What | Pros | Cons |
|--------|------|------|------|
| **A. Custom ReAct over LiteLLM** *(recommended)* | A thin, inspectable ReAct loop we own, using LiteLLM (300+/local models) + OpenTelemetry/Phoenix for traces | Full control of trajectory, verdict schema, structured findings — exactly what the course grades; no dead/vulnerable dependency; keeps the open/self-hosted goal | We write and maintain the loop (but it is small, and CAI "merely wrapped" LiteLLM + OTel) |
| **B. Strix** (`usestrix/strix`) | Adopt Strix as the Red foundation | Apache-2.0, actively maintained, PoC-validating (fits our `confirmed` taxonomy), LiteLLM/local models, CI/CD scanning | New dependency to learn; less control than A; verify maturity/fit |
| **C. CAI anyway** | Keep CAI, pinned + sandboxed, accept the risk | Matches the original context verbatim; CAI paper still citable | Archived, unmaintained, unpatched CVE; weakest defensibility to an anti-hype grader |

## Decision

**Option A — a custom ReAct loop over LiteLLM that we own.** Decided by Dani,
2026-11-21, with the CAI paper (arXiv:2504.06017) cited as prior art.

Dani's reasoning: ARES's whole premise is the adversarial hardening loop, and the
edge we test for is whether iterated hardening makes the app *safer* than a
single-pass tool — so **Strix is the benchmark adversary we measure against, not a
dependency we build on** (see [`../reference/strix.md`](../reference/strix.md)).
Owning the loop is also forced by our own constraints: the course grades an
**inspectable trajectory** (Strix doesn't expose its loop/trace), rule #1 wants
**structural scope**, the Red/Blue split and the iterative orchestrator
([ADR-0011](0011-iterative-adversarial-loop.md)) must wrap Red, and Strix is a
closed CLI, not a library. CAI (Option C) is out (archived + critical CVE); Strix
(Option B) is rejected **as the engine** but kept as the baseline.

**Every aspect of the custom loop is decided empirically** — model, loop shape,
tool surface, prompt scaffolding, step budget — by testing and benchmarking on the
local labs, not by picking from a paper. This ADR fixes only *that we build our
own*; the knobs are separate, measured decisions.

The Red agent is implemented behind the `RedEngine` interface
([`../../src/ares/red/engine.py`](../../src/ares/red/engine.py)) and always drives
tools **inside the scope-isolated container** ([ADR-0005](0005-tool-execution-model.md)).

## Consequences

- `cai-framework` is **not** a dependency; neither is Strix.
- Iteration 1 implements `CustomReActEngine` (a walking skeleton first), then each
  design knob becomes a measured experiment on the labs.
- Strix is the **single-pass baseline** in the eval ([`../EVALUATION.md`](../EVALUATION.md) §5, [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)).
- Resolves story #12 / task #13 (the foundation decision).

## Links

- Reference: [Strix](../reference/strix.md) (baseline, not engine) · [CAI](../reference/cai.md) (out)
- Decisions: [ADR-0005 shell-in-container](0005-tool-execution-model.md) · [ADR-0011 iterative loop](0011-iterative-adversarial-loop.md)
- Benchmark: [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)
