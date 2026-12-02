# Proposal

## Why

The confirmer is ARES's **independent scorer**: it owns the `confirmed` verdict (rule #2 — the
model proposes, the system proves). Before any engine comparison, that scorer has to be
trustworthy across more than one happy case. The state audit
([ares-current-state-audit.md](../../../docs/research/ares-current-state-audit.md), P0 #2) and
the strict `xfail` in [test_confirm.py](../../../tests/test_confirm.py) record a real defect:

> An inconclusive negative control can confirm a finding. Confirmation compares selected bodies
> while **losing response status**. A temporarily unavailable anonymous control can be treated
> as proof of denial.

Concretely, [`confirm._http_get_json`](../../../src/ares/red/confirm.py) returns `resp.json()`
and discards the status, so when the unauthenticated control returns `503` (or a transport
error), the control body does not resolve the compare-pointer, `anon_obj` is `None`, and
`None != victim_obj` is `True` — the loop treats *service unavailable* as *access denied* and
**confirms**. That inflates solve-rate and poisons any benchmark built on it.

One live View Basket confirmation is not evidence that the scorer can tell a real finding from a
false or inconclusive one. The next step the review names is: *validate independent scoring
across multiple cases* — a verified effect, a fixed negative control, and an ambiguous case on
**frozen evidence**, graded **case by case**, with read and write effects scored separately.

## What Changes

- **Harden the confirmer against inconclusive evidence.** The HTTP seam carries the response
  **status** (a small `Probe`); the exploit requests (victim + attacker) must **succeed**; and
  the anonymous negative control confirms protection only when it is **conclusive** — a transport
  failure, a `5xx`, or a `429` is treated as *inconclusive* and **never** confirms. A public
  resource (the anon request returns the same object) still refuses, unchanged. The strict
  `xfail` flips to a passing test.
- **Add a frozen, model-free scorer-validation harness** (`src/ares/eval/scoring.py`): labeled
  cases, each with **recorded** (frozen) request/response evidence and an expected verdict,
  graded **independently** and bucketed as *verified-effect*, *false-confirmation-avoided*, or
  *missing-evidence-held*. **Read** and **write** effects are tallied in **separate** buckets.
  The pass bar is **zero false confirmations** on the fixed/ambiguous cases and **no missed
  effect** on the positives.
- **A frozen case library** covering the five shapes the review asked for: the View Basket read
  IDOR (positive reference), a **different** positive objective (a second user's private basket),
  a **fixed negative control** (a public/shared resource — must not confirm), an **ambiguous**
  case (the anonymous control is *unavailable* — must hold), and a **write-effect** case (a write
  claim with no executed write — held as missing evidence; writes are out of reach in v1,
  recorded as a capability boundary, not a scorer fault).
- **CLI:** `ares score-check` runs the frozen suite and prints the per-case report and the
  aggregate confusion counts. No model, no network — reproducible on any checkout.
- **Live reference (Kali):** re-run the View Basket objective and one **different** objective
  against the resettable Juice Shop to supply a second independently-verified positive, recorded
  against this change. The fixed/ambiguous cases stay frozen (reproducible); the live target only
  supplies positives.

## Capabilities

### New Capabilities
- `red-independent-scoring`: what it means for the confirmer to score a case independently and
  correctly — robustness to inconclusive evidence, and a frozen multi-case validation that
  distinguishes a verified effect, a false confirmation, and missing evidence, read vs write.

## Impact

- **Code:** `src/ares/red/confirm.py` (carry status in the seam; inconclusive control never
  confirms; require the exploit requests to succeed). New `src/ares/eval/scoring.py` (the
  harness) and `src/ares/eval/scorer_cases.py` (the frozen case library). `src/ares/cli.py`
  (`ares score-check`).
- **Decision record:** a new **ADR (proposed)** records the inconclusive-control hardening and
  the frozen-case validation design with evaluated alternatives. `docs/DECISIONS.md` updated.
- **Tests:** `tests/test_confirm.py` (the `xfail` becomes a passing test; add explicit
  success/denial/public/inconclusive cases) and `tests/test_scoring.py` (the harness grades the
  five shapes into the right buckets, zero false confirmations, read/write separated).
  Deterministic — frozen evidence, no network, no model.
- **Scope/security:** no change to `GuardedRunner` / `ScopeGuard` / the allowlist. The write case
  is *held*, never executed; `http_request` stays read-only by default (RoE §4). No new host.

This is **v1** (one Red agent, broken access control, the pinned practice app). Engine A/B
(digest delivery) and any campaign beyond the reference positives are **out of scope** — kept in
their own changes so this scorer foundation stays measurable on its own.
