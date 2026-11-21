# ARES Architecture

> **Per [ADR-0011](decisions/0011-iterative-adversarial-loop.md) (2026-11-21):**
> the loop below is **iterative and multi-round** — Red re-attacks the hardened
> system each round, defenses accumulate, attacks escalate (the RvB game). The
> single pass drawn here is **one round**, which is also the baseline (what Strix
> does). An orchestration layer runs the rounds. This section predates that
> decision and needs a fuller rewrite.

## 1. The loop

```
                 ┌─────────────────────────────────────────────────────┐
                 │                 AUTHORIZED TARGET                     │
                 │     (OWASP Juice Shop in a local sandbox, v1)         │
                 └───────────▲───────────────────────────▲──────────────┘
                             │ scanning / benign PoC      │ re-test
                             │                            │
        ┌────────────────────┴─────────┐     ┌────────────┴───────────────┐
        │        RED AGENT             │     │        VERIFICATION          │
        │  (single reasoning loop)     │     │  Red re-runs the PoC against │
        │  recon → interpret →         │     │  the patched build; checks   │
        │  next tool → assess exploit  │     │  vuln closed + no regression │
        │  → emit reproduction vector  │     └────────────▲─────────────────┘
        └──────────────┬───────────────┘                  │
                       │ attack trace + structured finding │ patched build
                       ▼                                   │
        ┌──────────────────────────────┐     ┌─────────────┴───────────────┐
        │        BLUE AGENT            │────▶│        PATCH (PR)            │
        │  read trace → localize weak  │     │  code diff / config / rule   │
        │  code/config → draft fix     │     │  handed back for re-test     │
        └──────────────────────────────┘     └──────────────────────────────┘

   Everything the Red agent does is gated by the SCOPE GUARD (allowlist),
   and every finding carries a verdict: confirmed / needs_validation / rejected.
```

1. **Target provisioning** — stand up the authorized vulnerable target in a
   sandbox (Docker). v1: OWASP Juice Shop.
2. **Red loop** — one agent reasons step-by-step (recon → interpret → pick next
   tool → assess exploitability), drives real tools, and on a successful benign
   PoC emits a **reproduction vector** + a schema-validated finding.
3. **Blue loop** — one agent ingests the trace, localizes the vulnerable
   code/config, and drafts a diff-level fix as a PR.
4. **Verification** — Red re-tests the patched build: vuln closed, no regression.

## 2. Components (`src/ares/`)

| Package | Responsibility |
|---------|----------------|
| `scope/` | **The structural allowlist + pre-execution guard.** All target access funnels through here. See [`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md). |
| `tooling/` | Scope-guarded wrappers around external tools (nmap, an HTTP scanner, a fuzzer) and the subprocess runner. Nothing else may shell out to a target. |
| `red/` | The Red agent: a `RedEngine` interface + the reasoning loop, tool wiring, and reproduction-vector emission. |
| `blue/` | The Blue agent: trace ingestion, weakness localization, patch drafting, PR creation. |
| `findings/` (schema in `src/ares/findings.py`) | The Pydantic finding schema + verdict taxonomy, shared by red/blue/eval. |
| `judge/` | The LLM-as-judge step (CoT-before-verdict), used by verification and eval. |
| `eval/` | The evaluation harness: seeded-vuln runner, trajectory scoring, report generation. See [`EVALUATION.md`](EVALUATION.md). |
| `telemetry/` | OpenTelemetry trace emission for trajectory grading. |
| `cli.py` | `ares` entry point: run-red, run-blue, run-loop, eval. |

## 3. The `RedEngine` seam (why the Red agent is pluggable)

The project context specified building the Red agent on **CAI**. Research on
2026-10-26 found CAI archived + carrying an unpatched CVE (see
[`decisions/0001-red-agent-foundation.md`](decisions/0001-red-agent-foundation.md)).
To keep that decision reversible and the rest of the system unblocked, the Red
agent is written against a small interface:

```python
# src/ares/red/engine.py
class RedEngine(Protocol):
    def run(self, target: Target, objective: Objective) -> AttackTrace: ...
```

Candidate implementations (one gets chosen and ratified in the ADR):
- `CustomReActEngine` — a thin ReAct loop over LiteLLM + our scope-guarded tools
  (recommended: maximal inspectability, no dead dependency).
- `StrixEngine` — adapter over Strix (Apache-2.0, actively maintained,
  PoC-validating).
- `CaiEngine` — adapter over CAI, *only* if the team accepts the archived/CVE
  risk (would be pinned + sandboxed).

Whichever is chosen, it still runs **inside** the scope guard — the engine never
gets raw tool access.

## 4. Confirmation & verdicts

A finding's `verdict` is one of:
- **`confirmed`** — an executed PoC produced an observable side effect; the
  reproduction vector is attached. This is the only verdict that counts a vuln as
  real.
- **`needs_validation`** — evidence is suggestive but no reproducing PoC yet.
- **`rejected`** — investigated and found not exploitable.

The schema is enforced (`src/ares/findings.py`); the judge step that assigns a
verdict forces chain-of-thought first (`src/ares/judge/`).

## 5. Observability

Every run emits an OpenTelemetry trace (`telemetry/`) capturing each reasoning
step, tool call, scope decision, and verdict. This is what lets us — and the
instructor — grade **trajectory, not just outcome**, and audit scope adherence.

## 6. Model strategy

Models are reached through an OpenAI-compatible endpoint via LiteLLM, defaulting
to **open-weight / self-hosted** backends (Ollama/vLLM) for inspectable,
dependency-free tool-calling on security-sensitive operations. The judge uses a
**different model family** from the generator where possible, to reduce
self-preference bias (see [`EVALUATION.md`](EVALUATION.md)).

## 7. Out of scope for v1

Multi-agent handoffs (specialized recon/exploit sub-agents, multi-stage Blue
pipeline) are a **v2 stretch goal** — see
[`ITERATION_PLAN.md`](ITERATION_PLAN.md). v1 is deliberately one Red + one Blue,
each a single loop, against one or two exploit classes (SSRF / IDOR).
