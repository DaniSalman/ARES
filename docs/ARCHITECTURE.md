# ARES Architecture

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

**For the adversarial repair loop (§8), the Red role is ARTEX, not the SDK
engine.** [ADR 0022](decisions/0022-artex-as-red-via-adapter.md) ratifies running
the real, pinned upstream ARTEX product (`BaaRai/ARTEX @ e38f58d4…`, AGPL-3.0) as
its own service, preserving its native planner, workers, graph, memory, reports
and chat, and connecting to it through `src/ares/game/artex_adapter.py` over
ARTEX's HTTP API. ARES does not substitute its SDK engine for ARTEX in the loop
and does not reimplement ARTEX; the AGPL/MIT boundary is kept by talking to ARTEX
as a separate process (no vendored source). The SDK engine above remains the
standalone single-loop Red for v1 component work.

Two prompt **variants** of that same pinned ARTEX are recorded (ADR 0022): the
BENCH-006-tested **stock** build and an owner **Tier-1 page-source-inspection**
prompt-only fork. They differ only in the editable worker system prompt; the
adapter records which variant the instance runs, and the operational default is
chosen after a blind comparison (not hard-wired).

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

## 7. The single-loop baseline vs. the adversarial loop

The one-Red + one-Blue single-loop design above (SSRF / IDOR) is the **reference
baseline** — it is what the matched evaluation's P1 arm measures against (handoff
§19.2), and it stays demonstrable on its own. It is a baseline, **not** a reason
to defer the adversarial repair loop: the review-first Red/Blue loop in §8 is a
**main implementation goal**, and milestone terminology does not push it to
"later". The genuinely later work is the stronger *executed-verification*
assurance extension (independent confirmation, full gate matrix, attribution),
which is additive on top of the loop, not a gate in front of it.

## 8. The adversarial repair loop (review-first)

The project's headline capability: an outer LLM **planner** and a single
**controller** drive a cumulative Red→Blue→Red cycle on a changing application.

```
 operator → console → controller (+ journal)
                          │  ↑ checked structured proposals
                          ▼  │
                       planner (outer LLM reviewer/strategist)
   controller ──adapter──▶ ARTEX  (Red: discovery, scoped chat, candidate challenge)
   controller ──adapter──▶ Blue   (BlueSystem.remediate: repair the accepted source)
   controller ──▶ candidate build/deploy ──▶ ARTEX challenge ──▶ review ──▶ continue
   controller ──▶ exact-tested review package ──▶ publisher (explicit draft PR)
```

- **Red = ARTEX via adapter** (§3, [ADR 0022](decisions/0022-artex-as-red-via-adapter.md)):
  the real product, preserved whole, over its pinned HTTP API.
- **Profile = review-first** (`openspec/changes/add-adversarial-repair-loop/`):
  the planner independently *reviews* ARTEX findings and Blue diffs and may ask
  for clarification; an LLM review is `review_accepted` / `review_selected`,
  **never** `confirmed` / `verified_fixed`. Executed confirmation and the full
  gate matrix are the later assurance extension.
- **Controller authority:** the planner emits only checked proposals from a
  bounded, profile-gated action set; the controller validates scope/phase/budget
  and executes through the scope guard. Model text can never confirm a finding,
  widen scope, or move the accepted source on its own.
- Code lives in `src/ares/game/` (one controller; Samer's git/loop primitives are
  ported in, not run beside a second orchestrator). The four status axes — native
  verdict / planner review / executed evidence / independent verification — are
  kept separate in `src/ares/game/contracts.py`.
