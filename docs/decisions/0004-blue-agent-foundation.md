# ADR 0004 — Blue-agent foundation

- **Status:** ACCEPTED by Ibrahim Khaled (Blue owner) on behalf of the Blue
  team, 2026-11-20; other team members may revisit via a superseding ADR
- **Date:** 2026-11-20
- **Deciders:** Ibrahim Khaled (Blue owner), on behalf of the Blue team
- **Change:** [`openspec/changes/explore-blue-architectures/`](../../openspec/changes/explore-blue-architectures/)
  (design §7, tasks 1.1 and 6.0)

## Context

`BlueAgent.propose_patch` is a stub. `explore-blue-architectures` builds one
shared `BlueLoop`, a workspace-confined toolkit, and several arms (single,
phased, sweep, sample in v1; Finder/Patcher/QA and breaker in v2). These arms
are compared by `add-blue-eval-protocol`. Every ARES arm must sit on the **same**
foundation, so that framework differences never confound comparisons between
arms.

Requirements on the foundation:

- control flow that can express enforced phases, a sweep phase, sampling, and
  multi-role handoffs;
- provider-agnostic model access, so a cross-family judge
  (`ARES_JUDGE_MODEL_NAME`) and local models stay possible;
- trace export that can be converted to the eval protocol's normalized trace
  schema;
- no re-implementation of a full agent loop (`openspec/config.yaml`).

## Options

| Option | For | Against |
|--------|-----|---------|
| **LangGraph** | Graph-native control flow fits phased, sweep, FPQ and breaker. Provider-agnostic. Has checkpointing and OpenTelemetry instrumentation. | Adds a dependency surface. |
| Claude Agent SDK | Strong tool loop; maintained. | Tied to one provider. Phase gating would have to be written by hand. |
| OpenAI Agents SDK | Handoffs fit FPQ. | Tied to one provider in practice. |
| Minimal in-house loop | Smallest surface. | `openspec/config.yaml` warns against re-implementing an agent loop. |

## Decision

**LangGraph** for `BlueLoop` and all Blue arms. Models are reached through
**`langchain-litellm` (`ChatLiteLLM`)**, which sits on the existing `litellm`
dependency, so the Blue side stays provider-agnostic and shares the model layer
with the rest of ARES.

Also recorded: **`ares-blue-sample` is accepted as a v1 arm** (team sign-off
for explore task 6.0). It is one agent on the same single loop, run as
sequential best-of-N repetitions, with no role split, no inter-agent
communication, and the total budget kept.

## Consequences

- `langgraph` and `langchain-litellm` may now be added to `pyproject.toml`
  (explore task 3.2b). Nothing else is added for the foundation.
- Arms still code against the `BlueSystem` and `BlueLoop` interfaces, and unit
  tests still use a scripted fake LLM. No model calls happen in CI.
- The Blue loop runs inside the eval sandbox's rules: tools are
  workspace-confined, and the shell has no host networking.
- This decision does not touch `src/ares/scope/` or the Red foundation
  (ADR 0001).
- If LangGraph proves unsuitable, only the `BlueLoop` adapter (explore task
  3.2b) changes; arms and tools are unaffected.
