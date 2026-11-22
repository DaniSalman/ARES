# Spike findings — OpenAI Agents SDK as the Red loop

**Date:** 2026-11-22 · **Ran on:** Windows host, Python 3.14, `openai-agents==0.25.0`,
`litellm==1.110.2`, against live Lab 001. **Result: PASS.**

> Evidence, not a decision. Feeds the ADR-0001 reconsideration (#59/#60). The
> decision to adopt or not is Dani's.

## What the spike executed (rule #2 — observed, not claimed)

[`spike.py`](spike.py) ran the SDK's `Runner` loop with the model supplied by a class
we implement (`ScriptedModel`, no OpenAI in the path) over ARES's **real** tools:

```
final output: Confirmed cross-tenant IDOR. Stopping.
run items: 7 (types: ['MessageOutputItem', 'ToolCallItem', 'ToolCallOutputItem'])
finding: F-SPIKE-001 'IDOR on /api/documents/:id' verdict=confirmed
independent replay: HOLDS (Alice re-reads Bob's document)
SPIKE PASS
```

Proven end-to-end:

1. **The SDK replaces only the loop.** `Runner` orchestrated our real `GuardedRunner`,
   `ScopeGuard`, `confirm()` and `Finding` schema unchanged.
2. **The model layer is fully ours.** `Agent(model=<our Model>)` → the SDK never
   consulted the OpenAI provider. No `OPENAI_API_KEY` was used for inference.
3. **Scope still bites under the SDK loop.** The first scripted step targeted an
   out-of-scope host and our guard refused it before any process spawned; the loop
   continued correctly.
4. **Confirmation + independent replay hold.** The finding is `confirmed` by our code,
   and the stored PoC reproduces Alice reading Bob's `CONFIDENTIAL: Globex` document
   on a *separate* replay.
5. **The trajectory is extractable.** `result.new_items` exposes typed
   `ToolCallItem` / `ToolCallOutputItem` / `MessageOutputItem` — enough to emit our
   `{index, thought, action, observation}` JSONL (via items or a `RunHook`). The
   "inspectable trajectory" grading requirement survives.

## The model-freedom question (Dani's core concern) — settled

Routing the backbone LLM through LiteLLM, model chosen later by benchmark, **needs no
fork of the SDK.** Model selection resolves `isinstance(model, Model)` first; the
OpenAI provider is only a fallback for bare string names. Three routes, in order of
control:

1. `Agent(model=LitellmModel("<provider>/<model>", api_key=...))` — first-party, one line.
2. A custom `ModelProvider` so string names resolve to LiteLLM our way.
3. **Our own `Model` subclass wrapping `litellm` directly** (recommended) — one method
   (`get_response`), total control, zero OpenAI, and it *is* our existing
   `src/ares/red/model.py` seam re-expressed to the SDK interface. Also sidesteps the
   SDK's **beta** bundled-LiteLLM adapter.

Residual OpenAI "gravity", both neutralized: tracing exporter falls back to
`OPENAI_API_KEY` → set `RunConfig(tracing_disabled=True)` (wanted anyway, no phone-home);
the default `MultiProvider` constructs an OpenAI client eagerly but never calls it when
we pass our own `Model` (or pass a custom `model_provider` to avoid it entirely).

## Gain vs. cost (now empirical)

**Gain:** a maintained MIT loop we stop hand-maintaining; `@function_tool` (less schema
boilerplate); first-class **guardrails** (a clean home for Rule #1 scope), **handoffs**
(Red↔Blue later), **sessions** (multi-round memory); clean "built on the upstream of
CAI's loop" narrative.

**Cost:** the SDK owns the loop (we tweak via hooks, not by editing the loop); a new
dependency + learning curve; adopting it **amends ADR-0001** (which says we write the
loop and add no agent-framework dependency); and it is rework for a loop that already
works (37 tests green).

## Recommended shape (a recommendation, not a decision)

Adopt the SDK for the **loop + guardrails + handoffs + sessions**, and keep **our own
`Model` (LiteLLM seam)** as a thin `Model` implementation + `tracing_disabled=True`.
That gets the maintained engine *and* unconstrained, benchmark-driven model choice, with
the model path being code we control rather than the SDK's beta lane. ARES's value-add
(iterative Red↔Blue loop, confirmer, scope, eval) is untouched either way.

## What the spike did NOT test (honest gaps)

- **A real LiteLLM model call.** The model was scripted (deterministic, key-free). A
  real-model run is the same key-gated step as the live walking-skeleton run (task 6.2);
  fold a one-shot LiteLLM confirmation into that.
- **Streaming** (`Runner.run_streamed`) — unused; the non-streamed path suffices.
- **Scope as a first-class SDK tool-guardrail.** Here scope is enforced inside the tool
  (reusing `GuardedRunner`), which passed; elevating it to a tool-guardrail is a clean
  follow-up, not a blocker.
- **An A/B quality benchmark** hand-rolled-loop vs SDK-loop with the same real model —
  deferrable to the model benchmark (#59); the decisive questions here were feasibility,
  which the spike answers.
