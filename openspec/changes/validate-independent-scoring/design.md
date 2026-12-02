# Design

## Context

The confirmer ([confirm.py](../../../src/ares/red/confirm.py)) proves broken access control with
a cross-identity replay: the object fetched as the *attacker* returns the *victim*'s
authoritative content, and an unauthenticated control establishes that the resource is actually
protected (not public). The current implementation compares only the parsed bodies through the
`http_get` seam and **loses the HTTP status**, so it cannot tell *access denied* (a genuine
control) from *service unavailable* (an inconclusive control). The audit records this as P0 #2;
the strict `xfail` in [test_confirm.py](../../../tests/test_confirm.py) pins the exact failure.

This change hardens that one decision point and, separately, adds a **frozen** harness that
grades the scorer across labeled cases with no model and no network, so the discrimination is a
reproducible property of the checkout rather than a single live anecdote.

## Goals / Non-Goals

**Goals.** An inconclusive negative control never confirms. The exploit requests must succeed to
confirm. Validate the scorer across a verified effect, a fixed negative control, and an ambiguous
case on frozen evidence, graded case-by-case, read vs write separated, with zero false
confirmations as the bar.

**Non-Goals.** No change to the confirmer's verdict ownership (rule #2) or to its INTRINSIC,
cross-identity approach. No new scope authority. No engine comparison. No write *exploitation*
(RoE §4) — a write case is *held*, not executed. No change to the finding schema.

## Decisions

### Decision 1 — Carry the response status so an inconclusive control cannot confirm (chosen)

The defect is lost status. The fix gives the seam a status.

- **A. A small `Probe(body, status)` result carried through the seam (CHOSEN).** The live getter
  returns `Probe(body=resp.json()-or-text, status=resp.status_code)`; a transport error returns
  `Probe(body=None, status=None)`. `replay` then requires: victim **and** attacker requests
  `ok` (2xx); the compared objects equal and non-null; and the anonymous control is **conclusive
  and not public**. The control is *inconclusive* — and so **cannot** confirm — when its status
  is `None` (transport failure), `5xx`, or `429`. **Back-compat:** a getter that returns a bare
  body (every existing test fake) is wrapped as `Probe(body=…, status=200)`, so success/denial/
  public cases behave exactly as before; only genuinely inconclusive responses change outcome.
  Pros: targets the exact defect; no over-restriction; existing fakes untouched. Cons: the seam
  return type grows (absorbed by the wrapper).
- **B. Keep comparing bodies only.** Rejected: it is the defect — unavailability is
  indistinguishable from denial.
- **C. Require the control to be exactly `401`/`403`.** Rejected: real apps deny with a `200`
  error envelope, a `404`, or a redirect to login; demanding `401`/`403` would turn real IDORs
  into **false negatives**. We therefore treat the control as a denial unless it is *public*
  (2xx returning the victim object) or *inconclusive* (transport/`5xx`/`429`).

### Decision 2 — Validate on frozen (recorded) evidence, model-free (chosen)

- **A. Frozen evidence fixtures (CHOSEN).** Each case ships recorded responses keyed by
  `(path, identity-label-or-None)`; the harness builds a getter from them and calls the real
  `confirm()`. The scorer is exercised with **no model and no network**, so the result is
  reproducible and attributes an outcome to the scorer alone, not to discovery. The live target
  supplies only the positive reference, where a reset reproduces the start state.
- **B. Live-only validation.** Rejected: not reproducible, and it confounds the scorer with the
  agent's discovery and the app's state.

### Decision 3 — Grade each case independently; rank by false confirmations; split read/write (chosen)

Following the benchmark contract
([ares-red-evaluation-and-demo.md](../../../docs/research/ares-red-evaluation-and-demo.md)): each
case gets its own verdict and an expected label; the harness reports a per-case table and
aggregate counts — *verified effects*, *false confirmations* (the number that must be zero),
*held* (correctly non-confirmed), and *missed effects*. **Read** and **write** effects are
tallied in separate buckets, because a v1 read-only loop cannot positively confirm a write and
must not be scored as if it could.

## Risks / Trade-offs

- **Over-hardening → false negatives.** If a real denial were treated as inconclusive the scorer
  would miss real findings. Mitigation: only transport failure / `5xx` / `429` are inconclusive;
  every other non-public response is a denial. The positive cases in the suite guard against
  regression here.
- **The write case can never be a positive in v1.** `http_request` is read-only (RoE §4), so a
  write effect cannot be executed and the scorer holds it as *missing evidence*. This is a
  **capability boundary**, recorded as such — not a scorer fault and not a reason to relax RoE.
- **Frozen evidence can drift from the live app.** Mitigation: the positive fixtures are captured
  from the recorded live exchange and the live reference re-run checks they still hold.

## Migration Plan

Additive. The confirmer change is backward-compatible (bare-body getters wrap to a 200 probe);
the harness and CLI are new. Rollback = revert. The PR stays **draft** until the new ADR is
accepted, a teammate reviews, and the live reference re-run is recorded.

## Open Questions

- None blocking. A larger positive set and Wilson/sign-test intervals belong to the benchmark
  campaign (a later change), not to this scorer-correctness foundation.
