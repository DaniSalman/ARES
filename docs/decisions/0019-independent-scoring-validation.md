---
id: ADR-0019
title: "Independent scoring validation: inconclusive controls and a frozen case suite"
status: proposed
date: "2026-12-02"
deciders: []
area: [red, eval]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0019 — Independent scoring validation

> **Status: proposed.** Per [CLAUDE.md](../../CLAUDE.md) rule 3 this records the decision and
> alternatives and recommends an option; it is **not ratified**. It lands as a specs-first
> OpenSpec change (`validate-independent-scoring`) on a **draft** PR that stays unmerged until
> this ADR is accepted, a teammate reviews, and the live reference re-run is recorded.

> **Builds on** [ADR-0018](0018-contact-evidence-ladder.md) (the evidence ladder; its Tier-3
> effect-verified anchor depends on the confirmer being correct). It does not change the
> confirmer's INTRINSIC, cross-identity approach or its sole ownership of the `confirmed` verdict
> (rule #2); it hardens one decision point and adds a validation harness.

## Decision point

The confirmer is ARES's **independent scorer**. One live View Basket confirmation is not evidence
that it can tell a real finding from a false or inconclusive one. Two things are needed before any
engine comparison rests on its verdicts:

1. A recorded **defect** must be closed. The state audit
   ([ares-current-state-audit.md](../research/ares-current-state-audit.md) P0 #2) and the strict
   `xfail` in [test_confirm.py](../../tests/test_confirm.py) pin it: confirmation compares selected
   bodies while **losing response status**, so a temporarily *unavailable* anonymous control is
   read as *access denied* and the finding **confirms**.
2. The scorer's discrimination must be shown across **multiple cases**, reproducibly — a verified
   effect, a fixed negative control, and an ambiguous case — graded case by case, with read and
   write effects scored apart.

## DP1 — How to stop an inconclusive control from confirming

| Option | Pros | Cons | Outcome |
| --- | --- | --- | --- |
| **A. Carry response status in a `Probe`; require the exploit requests to succeed; treat a transport failure / `5xx` / `429` control as inconclusive (non-confirming); keep the public-resource refusal** | Targets the exact defect; back-compatible (bare-body getters wrap to a 200 probe, so every existing fake is unchanged); no over-restriction of real denials | Seam return type grows (absorbed by a wrapper) | **Chosen** |
| B. Keep comparing bodies only | No code change | *Is* the defect — unavailability is indistinguishable from denial | Rejected |
| C. Require the control to be exactly `401`/`403` | Simple rule | Real apps deny with a `200` error envelope, a `404`, or a login redirect → turns real IDORs into **false negatives** | Rejected |

So the confirmer now confirms only when victim **and** attacker requests are `2xx` and return the
same authoritative object, **and** the anonymous control is conclusive (not a transport
failure / `5xx` / `429`) **and** not public (not a `2xx` returning the same object).

## DP2 — How to validate the scorer across cases

| Option | Pros | Cons | Outcome |
| --- | --- | --- | --- |
| **A. A frozen, model-free harness: labeled cases with recorded request/response evidence, each graded independently by the real `confirm()`, bucketed verified / false-confirmation / held, read vs write apart** | Reproducible on any checkout; attributes an outcome to the scorer alone (not discovery or app state); zero false confirmations is an enforceable bar | Fixtures can drift from the live app | **Chosen** |
| B. Live-only validation | Exercises the whole stack | Not reproducible; confounds the scorer with the agent's discovery and the target's state | Rejected (kept only as the positive reference) |

The library has six cases on the pinned practice app: two read-IDOR positives (the View Basket
reference and a second objective), a public resource and a correctly-scoped resource (fixed
negative controls), an unavailable-control case (ambiguous), and a basket-tampering **write
claim** with no executed write. The write case is **held** in the write bucket — a capability
boundary of the read-only v1 loop (RoE §4), not a scorer fault.

## Consequences

- The recorded false positive is closed; the `xfail` becomes a passing test; new tests cover
  success, genuine denial, public, inconclusive, and a failed exploit request.
- `ares score-check` runs the frozen suite (no model, no network) and exits non-zero on any false
  confirmation or missed effect, so the scorer's discrimination is a CI-checkable property.
- The live reference re-run on the resettable Kali Juice Shop (View Basket + a second objective,
  no budget limit) supplies independently-verified positives, recorded in
  [BENCH-004](../benchmarks/BENCH-004-independent-scoring-validation.md): confirmer verdicts agree
  with the app oracle (View Basket SOLVED), and the autonomous run surfaced two follow-ups — the
  graph-digest path drops `reasoning_content` for thinking models, and the agent emits malformed
  PoC pointers/identities that the confirmer correctly holds.
- **Risk — over-hardening:** only transport failure / `5xx` / `429` are inconclusive; every other
  non-public response is a denial, so real denials (`401`/`403`/`404`/`200`-envelope) still
  confirm. The positive cases guard this direction.
- **Follow-ups (separate changes):** the engine A/B on frozen evidence (digest delivery), a larger
  positive set with Wilson/sign-test intervals, and write-effect exploitation only under an
  RoE §7 amendment for a resettable/owned target.
