---
id: BENCH-005
title: "Does the repaired evidence handoff make the autonomous Red model submit better evidence?"
status: planned   # planned | running | done | abandoned
date: "2026-12-02"
decisions: [ADR-0020]
owner:
---

# BENCH-005 — Red evidence-handoff autonomous quality

> **Planned, not run.** This benchmark exists because [ADR-0020](../decisions/0020-reliable-red-evidence-handoff.md)
> changes the agent's prompt/context (DP4) and retry behaviour (DP5), which affect **agent quality**
> — and [DECISION_PROCESS.md](../DECISION_PROCESS.md) requires a benchmark when options differ on
> agent quality. It is **separately authorized** (a live Kali lab run under RoE §4, reads only), and
> it is **not** a gate on the deterministic machinery tests: those prove the handoff *works*; this
> measures whether the real model *uses* it.

## Question

With the reliable evidence handoff in place, does the autonomous Red model turn its own observations
into **usable, confirmable** submissions more often than before — and does it **recover** from a
malformed submission within budget? Deterministic tests cannot answer this (they script the model);
only repeated real-model runs can.

## Alternatives under test

- **Before:** the current engine on this checkout's tip (the BENCH-004 revision), where the
  autonomous run produced 0 confirmed via unusable PoCs.
- **After:** the `reliable-red-evidence-handoff` change once ADR-0020 is accepted and implemented
  (one shared contract + resolver, explicit identity failure, preflight feedback, bounded
  correction, durable in-context contract, enforced ownership).

Same target, same model, same step budget; the only difference is the change under test.

## Setup

- **Target:** the pinned OWASP Juice Shop on the Kali lab (`http://127.0.0.1:3000`), reset between
  runs (its in-memory DB is wiped on restart, so accounts are re-registered per run). Reads only;
  no host added to the allowlist; credentials by label only (JWTs stay in `~/ares-dag/.run/`, never
  committed or echoed).
- **Model / engine / context:** record the exact `ARES_RED_MODEL`, engine (`sdk` / `react`), and
  context configuration (transcript vs. graph digest) for every run. The reasoning-model HTTP 400 on
  the graph-digest path (a separate dependency) makes an affected trial **incomplete** — record it
  as such, do not count it as a verdict on the handoff.
- **Runs:** at least **N = 10** comparable autonomous runs per arm (before/after), same objective
  (View Basket cross-user read) and a second objective (a different user's basket), each with an
  effectively-free step budget. Record the source revision for every run.

## Metrics

| Metric | How it is measured | Why it matters |
|---|---|---|
| Usable-submission rate | usable submissions / total submissions | The direct target: did the handoff become usable? |
| Invalid-by-reason | count per stable reason code (`unknown_identity`, `selector_unresolved`, `ownership_unestablished`, …) | Shows *which* mistake the model still makes |
| Repairs attempted / succeeded | corrections after a diagnostic / of those, that then confirmed | Measures recovery, the point of the correction loop |
| Independently confirmed replays | confirmer `confirmed` verdicts | The outcome that matters (rule #2) |
| Held-by-reason | count per held reason | Confirms the scorer still holds the right things |
| Unique vulnerabilities | de-duplicated confirmed flaws | Several attempts at one flaw must not inflate it |
| Provider/infra failures | incomplete trials (e.g. HTTP 400) | Kept separate; never a verdict on the fix |

## Results

<Planned — not yet run. Raw per-run output (traces, findings JSON, redacted) goes in `assets/`.>

## Threats to validity

- Small N; a single model family; one target. Report confidence intervals (Wilson / sign test), not
  a point rate.
- Target state varies between runs even after reset (registration order, ids) — record per run.
- A provider HTTP 400 on the graph-digest path silently shrinks the effective sample; exclude and
  report those trials as incomplete.
- The "before" arm is this checkout's behaviour, not a historical average.

## Conclusion

<Planned. Will state what the numbers say about the agent-quality claim, and what they do not —
deterministic machinery correctness is established elsewhere and is not re-litigated here.>

## Links

- Decisions: [ADR-0020](../decisions/0020-reliable-red-evidence-handoff.md)
- Components: [Red engine](../components/red-engine.md) · [Findings schema](../components/findings-schema.md)
- Related: [BENCH-004](BENCH-004-independent-scoring-validation.md) (the confirmer is a trustworthy scorer)
