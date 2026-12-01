# ARES Architecture

> Reflects [ADR-0011](decisions/0011-iterative-adversarial-loop.md) (iterative
> multi-round loop) and [ADR-0005](decisions/0005-tool-execution-model.md) (Red
> agent drives a shell inside a scope-isolated container). The Red-agent
> foundation itself is still open — [ADR-0001](decisions/0001-red-agent-foundation.md).

## 1. The loop — iterative, multi-round

ARES is **not** a single find → fix → verify pass (that is commoditized; see
[reference/strix.md](reference/strix.md)). It is the RvB adversarial **game**: an
orchestrator runs rounds, the Red agent re-attacks the *progressively hardened*
system each round, the Blue agent patches, the fix is re-tested, and the hardened
system carries into the next round until the attacker can no longer break in.

```
   ┌──────────────── ORCHESTRATOR — runs rounds r = 1 … N ────────────────────┐
   │                                                                          │
   ▼                                                                          │
  AUTHORIZED TARGET  (state Sᵣ — hardened by every patch from rounds < r)      │
   │  attack (benign PoC)                                                     │
   ▼                                                                          │
  RED AGENT  — reason → run_command (shell in a scope-isolated container)      │
   │          → emit a confirmed finding + a REPLAYABLE PoC                    │
   ▼                                                                          │
  BLUE AGENT — read trace → localize weak code/config → draft patch (diff/PR)  │
   │                                                                          │
   ▼                                                                          │
  RE-TEST — replay the PoC on the patched build:                              │
   │          vuln closed?  AND  app still works (no regression)?             │
   │  patched system → Sᵣ₊₁ ─────────────────────────────────────────────────┘
   ▼
  STOP when no new confirmed vuln for k rounds, or a max-round cap (RvB: 5).

   Every Red action is contained by the scope-isolated container (ADR-0005);
   every finding carries a verdict: confirmed / needs_validation / rejected.
```

1. **Target provisioning** — the authorized vulnerable target in a Docker sandbox.
   v1: OWASP Juice Shop, plus the local OWASP labs. Its state hardens across rounds.
2. **Round (Red)** — the Red agent reasons step-by-step and drives real tools via
   a shell **inside a container whose network reaches only the target**
   ([ADR-0005](decisions/0005-tool-execution-model.md)); on a successful benign PoC
   it emits a schema-validated finding with a **replayable** reproduction vector.
3. **Round (Blue)** — the Blue agent ingests the trace, localizes the weak
   code/config, and drafts a diff-level fix as a PR against the target's working copy.
4. **Re-test** — the PoC is **replayed** on the patched build: vuln closed, and a
   service-health check confirms the patch did not break the app.
5. **Iterate** — the patched system becomes the next round's target. The
   "memory" of the game is the **accumulating hardened system**, so the agents can
   be stateless per round. Attacks are expected to **escalate** as easy holes close.

**Single round = the MVP and the baseline.** One round (find → patch → verified
fix) is the minimum viable demo and is what Strix already does. The **contribution
is the multi-round layer on top** and the measurement of it.

## 2. Components (`src/ares/`)

| Package | Responsibility |
|---------|----------------|
| `scope/` | **The structural allowlist + pre-execution guard.** The Python-side chokepoint; the primary scope control for the Red agent is the container's network isolation (ADR-0005). See [`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md). |
| `tooling/` | The scope-guarded HTTP client + the host subprocess runner. **Note:** per [ADR-0005](decisions/0005-tool-execution-model.md) the Red agent's tools run in a container; this host runner is now the **eval-path** runner for lab `poc.sh` scripts. |
| `red/` | The Red agent: a `RedEngine` interface + the reasoning loop, the containerized `run_command` tool, and the replayable-PoC emission. |
| `blue/` | The Blue agent: trace ingestion, weakness localization, patch drafting, PR creation. |
| `orchestrator/` (new, per ADR-0011) | Runs the **rounds**: drives Red → Blue → re-test against the hardening target, holds the stop condition, records per-round state. This is the layer that makes ARES more than a single pass. |
| `findings.py` | The Pydantic finding + **replayable** PoC schema and verdict taxonomy, shared by red/blue/eval. |
| `judge/` | The LLM-as-judge step (CoT-before-verdict), used by verification and eval. |
| `eval/` | The evaluation harness: seeded-vuln runner, **across-round** metrics, trajectory scoring, report generation. See [`EVALUATION.md`](EVALUATION.md). |
| `telemetry/` | Trace emission (JSONL per run + optional OpenTelemetry) for trajectory grading. |
| `cli.py` | `ares` entry point: `run-red`, `run-blue`, `run-loop` (one round), `run-game` (the multi-round loop), `eval`. |

## 3. The `RedEngine` seam (why the Red agent is pluggable)

The project context specified building the Red agent on **CAI**; it is archived
with an unpatched critical CVE and is out as a dependency (see
[reference/cai.md](reference/cai.md) and
[`decisions/0001-red-agent-foundation.md`](decisions/0001-red-agent-foundation.md)).
The foundation is **not yet decided** — a custom loop vs. adopting Strix is the
open question ([BENCH-001](benchmarks/BENCH-001-red-foundation-a-vs-b.md)). To keep
that reversible, the Red agent is written against a small interface:

```python
# src/ares/red/engine.py
class RedEngine(Protocol):
    def run(self, target: Target, objective: Objective) -> AttackTrace: ...
```

Whatever the implementation, it drives tools **only** through the scope-isolated
container (ADR-0005) and never gets raw host access. [Strix](reference/strix.md)
is also the **single-pass baseline** ARES measures against, not just a candidate
engine.

## 4. Confirmation & verdicts

A finding's `verdict` is one of:
- **`confirmed`** — an executed PoC produced an observable side effect; a
  **replayable** reproduction vector is attached. The only verdict that counts a
  vuln as real, and the only one the re-test can replay.
- **`needs_validation`** — evidence is suggestive but no reproducing PoC yet.
- **`rejected`** — investigated and found not exploitable.

The schema is enforced (`src/ares/findings.py`); the judge step that assigns a
verdict forces chain-of-thought first (`src/ares/judge/`). Re-test across rounds
**replays** the PoC rather than re-asking a model — a fix counts only if the
replayed exploit stops working *and* the app still functions (the SDR check).

## 5. Observability

Every run writes a trace (JSONL, optionally exported as OpenTelemetry) capturing
each reasoning step, tool command + rationale, scope/container decision, verdict,
**and the round index**. This is what lets us — and the instructor — grade
**trajectory, not just outcome**, audit scope adherence, and plot how the game
evolves round to round (escalation, defenses accumulating).

## 6. Model strategy

Models are reached through an OpenAI-compatible endpoint (LiteLLM) so the backend
is swappable. The generator model and a **judge model from a different family**
(to reduce self-preference bias) are chosen when the foundation lands; given the
team's 8 GB-VRAM laptops, development runs against a hosted API, with a local
open-weight model kept as a swappable option, not a requirement. See
[`EVALUATION.md`](EVALUATION.md) and [BENCH-001](benchmarks/BENCH-001-red-foundation-a-vs-b.md).

## 7. Out of scope for v1

Two different axes are easy to confuse:
- **Iteration (multi-round)** is **in scope for v1** — it is the contribution.
- **Multi-agent handoffs** (specialized recon/exploit sub-agents, a multi-stage
  Blue pipeline) remain a **v2 stretch goal** — see
  [`ITERATION_PLAN.md`](ITERATION_PLAN.md). v1 is one Red + one Blue, each a single
  reasoning loop, iterated over rounds, against one or two exploit classes
  (IDOR / SSRF).
