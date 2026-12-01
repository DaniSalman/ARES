---
id: ADR-0014
title: "Red loop substrate: adopt the OpenAI Agents SDK, keeping our own model seam"
status: accepted
date: "2026-11-22"
deciders: [Dani]
area: [red]
prs: []
issues: [59, 60]
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0014 — Red loop substrate: the OpenAI Agents SDK

> **Amends [ADR-0001](0001-red-agent-foundation.md).** ADR-0001 decided "a custom
> ReAct loop over LiteLLM that we write and maintain; no agent-framework dependency."
> This ADR keeps everything else ADR-0001 decided (CAI out as a dependency; Strix the
> benchmark baseline, not the engine) but changes *who writes the loop plumbing*: we
> build on the OpenAI Agents SDK instead of hand-rolling it.

## Decision point

[ADR-0001](0001-red-agent-foundation.md) chose a hand-rolled ReAct loop, with "every
knob decided empirically." The walking skeleton implemented that loop (~300 lines,
37 tests green). The open knob: **keep hand-rolling the loop, or re-base it on the
OpenAI Agents SDK** (`openai-agents`) — the maintained MIT upstream of CAI's own loop?
The hard constraint from Dani: whatever the substrate, the **backbone LLM must stay a
free, benchmark-chosen value routed through LiteLLM**, never OpenAI-locked.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Keep the hand-rolled loop** | our `CustomReActEngine` (ADR-0001) | total control; already works + tested; zero new deps; model layer already LiteLLM-equal | we maintain loop/tool-dispatch/history plumbing; we re-build guardrails, handoffs, sessions ourselves as the agent grows |
| **B. OpenAI Agents SDK, our own model seam** *(chosen)* | SDK `Runner` for the loop + `@function_tool` + guardrails + handoffs + sessions; our own `Model` (the LiteLLM seam) injected; tracing disabled | maintained MIT loop we stop hand-maintaining; first-class guardrails (home for rule #1), handoffs (Red↔Blue), sessions (multi-round); upstream of CAI's loop (clean narrative) | SDK owns the loop (we tweak via hooks); new dependency + learning curve; amends ADR-0001; rework of a working loop |
| **C. SDK including its bundled LiteLLM adapter** | as B, but use the SDK's `LitellmModel` | one-line model wiring | the SDK's LiteLLM support is **beta / best-effort**; less control of the model path than our own seam |

## Evaluation criteria

In priority order: (1) model freedom — any LiteLLM backbone, chosen by benchmark;
(2) inspectable trajectory (graded); (3) structural scope (rule #1) survives;
(4) leverage a maintained foundation vs. maintain our own; (5) effort to adopt.

## Evidence

A runnable spike ([`../../spikes/sdk-loop/`](../../spikes/sdk-loop/), findings in
[FINDINGS.md](../../spikes/sdk-loop/FINDINGS.md)) ran the SDK `Runner` over ARES's real
`GuardedRunner`, `ScopeGuard` and `confirm()` against live Lab 001 and **passed**:

- **Model fully ours, no OpenAI in the path.** The SDK resolves
  `Agent(model=<our Model instance>)` directly (source: model selection checks
  `isinstance(model, Model)` first; the OpenAI provider is only a fallback for bare
  string model names). So routing through LiteLLM needs **no fork** — three routes
  exist, the chosen one being our own `Model` subclass wrapping `litellm` (our existing
  `src/ares/red/model.py` seam, re-dressed), which also avoids the SDK's beta adapter.
- **Scope still bites** under the SDK loop (an out-of-scope step was refused before any
  spawn).
- **Rule #2 holds:** the finding was code-confirmed and its PoC replayed independently
  (Alice re-read Bob's `CONFIDENTIAL: Globex` document).
- **Trajectory is extractable** from `result.new_items` (typed tool-call / output /
  message items) → our `{index, thought, action, observation}` JSONL survives.
- Residual OpenAI "gravity" (tracing export key; eager `MultiProvider` client) is
  neutralized by `tracing_disabled=True` and passing our own `Model`/`model_provider`.

## Benchmark needed?

**No for the substrate choice** — the decisive questions were *feasibility* (model
freedom, scope, confirmation, trajectory), answered by the spike. A real-model A/B
(hand-rolled vs SDK, same LiteLLM model) folds into the **model benchmark (#59)**, and
a single real-model run seals the LiteLLM path alongside the live walking-skeleton run
(task 6.2) — the spike's model was scripted (deterministic, key-free).

## Decision

**Option B — build the Red loop on the OpenAI Agents SDK, injecting our own
LiteLLM-backed `Model`, with SDK tracing disabled.** Accepted by Dani, 2026-11-22.

Shape: the SDK provides the loop (`Runner`), tool ergonomics (`@function_tool`),
guardrails, handoffs and sessions. ARES keeps ownership of: the Agent configuration and
prompt, the **model seam** (`red/model.py` as a `Model` implementation, so the backbone
LLM is any LiteLLM model, chosen by benchmark — #59), the scope guard (in-tool now;
may graduate to an SDK tool-guardrail), the confirmer, the findings schema, and the
iterative Red↔Blue orchestrator (ADR-0011). CAI stays out as a dependency and Strix
stays the baseline — those parts of ADR-0001 are unchanged.

## Consequences

- **`openai-agents` becomes a runtime dependency** of the Red agent; `red/engine.py`'s
  `CustomReActEngine` is re-based onto the SDK (the `RedEngine` seam/interface stays, so
  the swap is contained). This lands as its own **OpenSpec change** (specs-first), not an
  ad-hoc rewrite.
- **ADR-0001 is amended** (loop-ownership + no-framework clauses only); a forward note is
  added there.
- **The `red-walking-skeleton` change needs reconciliation** — its design/specs/tasks
  assume the hand-rolled loop. Sequencing (land it as-is then follow up, vs re-base it
  before it lands) is an open implementation question for Dani.
- **`red/model.py` is kept**, re-expressed to the SDK `Model` interface — the LiteLLM
  seam is the thing that guarantees model freedom.
- **Tracing is disabled** by default (no phone-home of attack traffic); our own JSONL
  trajectory is emitted from run items / a `RunHook`.
- **Revisit if:** the SDK's model interface or licence changes materially, or its
  overhead proves to fight the iterative orchestrator.

## Links

- Amends: [ADR-0001 foundation](0001-red-agent-foundation.md)
- Related: [ADR-0011 iterative loop](0011-iterative-adversarial-loop.md) · [ADR-0013 inherit CAI ideas](0013-inherit-cai-ideas.md)
- Spike / evidence: [spikes/sdk-loop/](../../spikes/sdk-loop/) · [FINDINGS.md](../../spikes/sdk-loop/FINDINGS.md)
- Reference: [CAI](../reference/cai.md) · [Strix](../reference/strix.md)
- Issues: model choice (#59), Red tool set (#60)
