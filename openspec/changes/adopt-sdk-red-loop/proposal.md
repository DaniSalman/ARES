# Proposal

## Why

[ADR-0014](../../../docs/decisions/0014-red-loop-substrate-sdk.md) (accepted, amends
ADR-0001) decided to build the Red agent's loop on the **OpenAI Agents SDK**
(`openai-agents`) — the maintained, MIT upstream of CAI's own loop — instead of the
hand-rolled ReAct loop, while keeping the backbone LLM a free, benchmark-chosen LiteLLM
model (never provider-locked). This stops us maintaining loop plumbing and gives us
first-class guardrails, handoffs and sessions for the later Red↔Blue iterations, without
surrendering the trajectory control, structural scope, or code-confirmation that the
course grades. A passing spike ([`spikes/sdk-loop/`](../../../spikes/sdk-loop/)) already
proved the SDK `Runner` drives our real guard, runner and confirmer to a code-confirmed,
independently-replaying IDOR with a model object we own (no OpenAI in the path).

## What Changes

- **Re-base the Red loop onto the SDK** behind the existing `RedEngine` seam
  ([src/ares/red/engine.py](../../../src/ares/red/engine.py)): a new `SdkReActEngine`
  conforming to the `RedEngine` Protocol, using the SDK `Agent` + `Runner`.
- **Keep the model seam ours.** Inject a LiteLLM-backed `Model` built from
  [src/ares/red/model.py](../../../src/ares/red/model.py), so the backbone LLM stays any
  LiteLLM model (chosen later by benchmark, #59). The OpenAI provider is never consulted.
- **Map the two actions to SDK tools.** `run_command` and `emit_finding` become
  `@function_tool`s whose bodies call the **unchanged** `GuardedRunner` / `ScopeGuard`,
  `confirm()`, and `findings.py`.
- **Disable SDK tracing** (`tracing_disabled=True`) so no trajectory/target data is sent
  to any third-party telemetry.
- **Emit our JSONL trajectory** (`{index, thought, action, observation}`) from the SDK
  run items, preserving the inspectable-trajectory contract.
- **Add `openai-agents` to runtime dependencies**; reconcile the `openspec/config.yaml`
  context line and the `red/engine.py` docstring that still say "custom ReAct loop we
  write" (now amended by ADR-0014).
- **Keep the hand-rolled `CustomReActEngine`** as the single-pass **baseline** behind the
  same `RedEngine` seam (enables a hand-rolled-vs-SDK comparison for #59). No **BREAKING**
  change: the `RedEngine` interface, `Finding` schema, and CLI surface are preserved.

## Capabilities

### New Capabilities
<!-- none -->
None.

### Modified Capabilities
<!-- none -->
None. This change is a **substrate swap** behind the `RedEngine` seam: every externally
observable Red-agent behaviour — scope-guarded execution, the bounded reasoning loop,
code-confirmed findings, the cross-identity proof, the replayable PoC, and the inspectable
trajectory — is **unchanged**. Only the loop's *implementation* moves onto the SDK, so
there is no spec-level behaviour delta. The change sets `skip_specs: true`; the
architectural decision is recorded in ADR-0014, not invented as a spec requirement.

## Impact

- **Code:** `src/ares/red/engine.py` (new `SdkReActEngine`; keep `CustomReActEngine`),
  `src/ares/red/model.py` (expose a `Model` adapter over the LiteLLM seam),
  `src/ares/cli.py` (select the engine), new unit tests mirroring the spike (fake `Model`,
  no network), plus docstring/README reconciliation.
- **Dependencies:** adds `openai-agents` (MIT) to runtime deps; `litellm` already present.
- **Config / decisions:** `openspec/config.yaml` context line reconciled to ADR-0014;
  ADR-0001 already carries the amendment note.
- **Scope safety (rule #1):** tool access is **unchanged** — every command still flows
  through `GuardedRunner.check()` on the `docs/RULES_OF_ENGAGEMENT.md` allowlist before any
  process spawns; the SDK only orchestrates the calls. The allowlist is neither weakened
  nor bypassed. (Elevating the check to a first-class SDK tool-guardrail is a noted
  follow-up, not part of this change.)
- **Out of scope (v1):** the real-model run (key-gated; rides with walking-skeleton task
  6.2), SDK streaming (`Runner.run_streamed`), moving scope into an SDK tool-guardrail,
  and any Red↔Blue / multi-round orchestration (that is ADR-0011 work, v2-leaning).
