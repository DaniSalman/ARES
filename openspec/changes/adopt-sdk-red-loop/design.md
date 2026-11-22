# Design

## Context

See [proposal.md](proposal.md) for motivation and
[ADR-0014](../../../docs/decisions/0014-red-loop-substrate-sdk.md) for the decision.
Current state: the Red agent is a hand-rolled loop, `CustomReActEngine`, behind the
`RedEngine` Protocol in [src/ares/red/engine.py](../../../src/ares/red/engine.py). It
calls a LiteLLM seam ([red/model.py](../../../src/ares/red/model.py)), dispatches
`run_command` through [GuardedRunner](../../../src/ares/tooling/runner.py) and
`emit_finding` through the [confirmer](../../../src/ares/red/confirm.py), and writes a
`{index, thought, action, observation}` JSONL trajectory. A spike
([spikes/sdk-loop/](../../../spikes/sdk-loop/)) proved the OpenAI Agents SDK `Runner` can
drive those same components with a model object we supply. Constraints that bind this
design: scope is **structural** (allowlist checked before any spawn, never prompted);
"confirmed" requires an executed PoC; every prompt restates authorization + scope.

## Goals / Non-Goals

**Goals:**
- Run the Red loop on the SDK while every observable behaviour stays identical.
- Keep the backbone LLM any LiteLLM model, chosen by benchmark — no provider lock-in.
- Contain the blast radius: the swap lives behind `RedEngine`; the hand-rolled engine
  survives as the baseline.
- No third-party telemetry: nothing about the target or trajectory leaves the host.

**Non-Goals:**
- A real-model run (key-gated; rides with walking-skeleton task 6.2).
- SDK streaming, handoffs, sessions, or Red↔Blue orchestration (later changes).
- Moving scope enforcement into an SDK tool-guardrail (noted follow-up; the in-tool
  structural check is unchanged here).

## Decisions

- **D1 — New `SdkReActEngine`, keep `CustomReActEngine`.** Add a second `RedEngine`
  implementation rather than rewriting the first in place. *Why:* the `RedEngine`
  Protocol exists to make engines swappable; keeping both gives a hand-rolled-vs-SDK
  baseline for the model benchmark (#59) and an instant rollback. *Alternative:* replace
  in place — rejected (loses the baseline and the safety net).
- **D2 — Our own `Model`, not OpenAI, not the SDK's LiteLLM adapter.** Implement one
  `Model` subclass whose `get_response` delegates to our existing LiteLLM seam
  (`red/model.py`), and pass it as `Agent(model=<instance>)`. *Why:* the SDK resolves an
  `isinstance(model, Model)` instance directly — the OpenAI provider is never consulted,
  so there is no provider lock-in and no fork. *Alternatives:* the SDK's `LitellmModel`
  (bundled but **beta/best-effort** — less control of the model path); the default OpenAI
  provider (rejected — lock-in, violates the model-freedom goal).
- **D3 — Actions as `@function_tool`s over unchanged components.** `run_command` and
  `emit_finding` are thin SDK tools whose bodies call `GuardedRunner`, `confirm()`, and
  `findings.py` verbatim. *Why:* the SDK replaces only orchestration; the security-bearing
  code is reused, not reimplemented.
- **D4 — Scope stays a deterministic in-tool check.** `run_command` calls
  `GuardedRunner.run(...)`, which runs `ScopeGuard.check(target)` (default-deny) before
  any process spawns. *Why:* rule #1 demands a structural, non-LLM gate; the SDK loop
  never sees a target the guard has not cleared. An out-of-scope target yields a REFUSED
  observation, exactly as today. *Alternative:* an SDK tool-guardrail — a good future home,
  but it must stay a deterministic function (never an LLM guardrail); deferred.
- **D5 — Tracing disabled, no telemetry egress.** Run with
  `RunConfig(tracing_disabled=True)`. *Why:* the SDK's tracer otherwise exports spans
  (LLM/tool inputs/outputs) to a remote backend — unacceptable for attack traffic. We also
  avoid needing any `OPENAI_API_KEY`: with our own `Model` and tracing off, no OpenAI call
  is ever made (the spike confirmed this).
- **D6 — Reconstruct our JSONL trajectory from run items.** After `Runner.run_sync`,
  derive `{index, thought, action, observation}` from `result.new_items`
  (`MessageOutputItem` → thought, `ToolCallItem` → action, `ToolCallOutputItem` →
  observation), or via a `RunHook`. *Why:* preserves the graded inspectable-trajectory
  contract without the SDK's remote tracer. *Alternative:* SDK tracing export — rejected
  (phones home).
- **D7 — Engine selection, hand-rolled stays default for now.** The CLI picks the engine
  (`--engine react|sdk`, default `react`) until the real-model run (6.2) validates the SDK
  path with a live model; flip the default in a follow-up. *Why:* don't make an unproven
  (against a real model) path the default; the seam makes the switch a one-liner.
- **D8 — Sync wrapper.** `RedEngine.run(...)` is sync; call `Runner.run_sync(...)` inside
  it. *Why:* keeps the interface and the CLI unchanged; the SDK's async loop is an
  implementation detail.

## Risks / Trade-offs

- **SDK is pre-1.0 (0.25.0), API may churn** → pin `openai-agents` to a known-good version;
  keep `SdkReActEngine` a thin adapter so breakage is contained to one file behind
  `RedEngine`.
- **Eager `MultiProvider` constructs an OpenAI client / may want `OPENAI_API_KEY`** →
  neutralised by passing our own `Model` (provider never used) and `tracing_disabled=True`;
  the spike ran clean with only a never-used dummy key set defensively.
- **Beta LiteLLM adapter in the SDK** → sidestepped entirely by D2 (our own `Model`).
- **Determinism in CI** → unit tests inject a fake `Model` (scripted output items), no
  network and no key — exactly the spike's pattern; the confirmer still runs for real
  against the live lab so a `confirmed` verdict is genuine.
- **`max_turns` behaviour differs** (SDK raises `MaxTurnsExceeded`) → catch it and return
  the partial trace, preserving the "bounded loop, no confirmed finding at budget" behaviour
  the hand-rolled engine has.
- **Trajectory mapping drift** (SDK item types vs our 4-field schema) → covered by a unit
  test asserting one JSONL entry per step, mirroring the existing engine test.

## Migration Plan

1. Add `openai-agents` to runtime deps (pinned); reconcile the `config.yaml` context line
   and `red/engine.py` docstring to ADR-0014.
2. Add a `Model` adapter over `red/model.py`; add `SdkReActEngine` behind `RedEngine`.
3. Port the two actions to `@function_tool`; reuse guard/confirm/findings unchanged.
4. Reconstruct the JSONL trajectory from run items; keep the trace-path contract.
5. Mirror the spike as deterministic unit tests (fake `Model`); keep `CustomReActEngine`
   tests green. Wire `--engine` selection in the CLI (default `react`).
6. **Rollback:** the `RedEngine` seam — select `react` and the SDK path is inert.

## Open Questions

- When the real-model run (6.2) seals the SDK path, do we flip the CLI default to `sdk` and
  retire `CustomReActEngine` to a pure benchmark baseline, or keep both long-term? Safely
  deferrable — it changes neither the specs, the approach, nor this task breakdown.
