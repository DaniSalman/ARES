# Spike: OpenAI Agents SDK as the Red loop (throwaway)

> **Status:** spike / evidence only — **not** part of the shipped code, and not a
> commitment. It exists to inform the loop-substrate decision (the ADR-0001
> reconsideration): *keep our hand-rolled ReAct loop, or re-base it on the OpenAI
> Agents SDK?* See [docs/decisions/0001-red-agent-foundation.md](../../docs/decisions/0001-red-agent-foundation.md).

## The question it answers

Dani's requirement: **use the SDK** (maintained, batteries included) **but keep the
backbone LLM a free, benchmarked choice** — never OpenAI-locked, routed through
LiteLLM so we pick the model later. Is that possible without forking the SDK?

## What `spike.py` demonstrates

The SDK's `Runner` loop drives **ARES's real components** — nothing is stubbed
except the model, which is supplied by a class **we** write:

1. **Model layer is ours, no OpenAI in the path.** `ScriptedModel` implements the
   SDK's `Model` interface. The SDK resolves `Agent(model=<Model instance>)`
   directly; the OpenAI provider is only a fallback for bare string model names.
   The real version swaps `ScriptedModel` for `LitellmModel(model=..., api_key=...)`
   or our own `litellm`-backed `Model` — **nothing else changes.**
2. **Scope still bites under the SDK loop.** The first scripted step targets an
   out-of-scope host; our `GuardedRunner` / `ScopeGuard` refuses it before any
   process spawns.
3. **Rule #2 holds.** The finding is code-confirmed by our `confirm()` (Alice reads
   Bob's `CONFIDENTIAL: Globex` doc), and the stored PoC `replay()`s independently.

## Run it

```bash
# A dedicated spike venv (NOT the project venv) with the SDK + project installed:
python -m venv <spike-venv>
<spike-venv>/bin/pip install -e . "openai-agents[litellm]"
# node must be on PATH (Lab 001). No model API key needed — the model is scripted.
<spike-venv>/bin/python spikes/sdk-loop/spike.py
```

Green output ends with `SPIKE PASS`. A real-model run needs only a different
`model=` line and a provider key — the loop, tools, guard and confirmer are identical.
