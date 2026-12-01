---
id: ADR-0011
title: "ARES is an iterative adversarial hardening loop, not a single find-fix-verify pass"
status: accepted
date: "2026-11-21"
deciders: [Dani]
area: [red, blue, eval]
prs: []
issues: []
benchmarks: [BENCH-001]
supersedes:
superseded_by:
---

# ADR-0011 — ARES is an iterative adversarial hardening loop, not single-pass

## Decision point

Is ARES a **single pass** (find → patch → verify the fix, once per vulnerability)
or the **iterative, multi-round adversarial game** (RvB): the attacker keeps
pressuring the progressively hardened system round after round, defenses
accumulate, and attacks escalate? This defines ARES's actual contribution and how
we answer "you're doing what already exists."

## Evidence (verified 2026-11-21)

**Strix already does the single pass — it is commoditized.** Confirmed from
Strix's own pages (see [reference/strix.md](../reference/strix.md)):
- Re-runs the exploit after patching: *"the agent replays its own exploit
  afterward to see whether it still works"* ([ai-pentest-agent](https://www.strix.ai/ai-pentest-agent)).
- Fix as a merge-ready PR; *"confirm the exploit no longer works … no longer
  exploitable afterward"* ([auto-fix](https://www.strix.ai/features/auto-fix)).
- Regression/review: run the project's test suite; an independent reviewer
  withholds the patch if "an existing workflow breaks" ([PR #1777](https://github.com/usestrix/strix/pull/1777), merged 2026-11-19).

**What Strix verifiably does NOT do** (checked across all three pages + the PR):
no multi-round, no iteration, no re-attacking a hardened system, no escalation,
no red-vs-blue / self-play framing. It handles **each finding once**: find → fix →
verify → PR → close. Linear.

**RvB's contribution is exactly the part Strix lacks:** the iterative game —
rounds, "externalized memory" (the accumulating patched system is the state),
attacks escalating as defenses rise, measured with TDSR / FDSR / SDR and
attack-coverage growth across rounds.

**The problem this exposed:** ARES's own docs (`ARCHITECTURE.md §1`,
`ITERATION_PLAN.md`, `EVALUATION.md`) currently describe a *single pass* — which is
what Strix already is. As written, ARES ≈ a smaller, transparent Strix, and that
pitch does not survive an anti-hype grader.

## Decision

**ARES is the iterative adversarial hardening loop.** Across multiple rounds, the
Red agent re-attacks the hardened system, the Blue agent patches, the fix is
re-tested, and the next round runs against the now-patched system — until a stop
condition. The single find-fix-verify pass is explicitly the **baseline**
(Strix, and an ARES single-round ablation), **not** the target. Decided by Dani,
2026-11-21.

### Honest framing (part of the decision)

ARES's contribution is **not** a novel capability — the loop exists (Strix) and
the iterative game is RvB's (Jan 2026). ARES's contribution is a **controlled
reproduction and rigorous measurement** of the iterative mechanism, with Strix as
the single-pass baseline. We do **not** claim "better than Strix." For an
anti-hype course graded on trajectory and rigor, a measured study of a 2026
mechanism against a commercial baseline is the right, defensible framing.

**What we say if grilled ("I can do this at the press of a button"):** "Strix is
single-pass find-fix-verify — correct, and our baseline. ARES studies the
*iterative* RvB game Strix doesn't implement: does repeated adversarial pressure
produce fixes that generalize and hold across rounds without degrading the
service (TDSR/FDSR/SDR + escalation)? Plus the LLM-judge reliability of the
verification step, built transparently with structural scope."

## Consequences (how we move on)

- **Architecture gains an orchestration layer** that runs rounds:
  `round r → Red attacks the current (hardened) system → confirmed findings →
  Blue patches → re-test → round r+1 on the patched system`, until no new
  confirmed vuln for *k* rounds or a max-round cap. The agents can stay stateless
  per round; the **patched system is the memory**.
- **Red must re-attack a changed target each round**, and ideally escalate rather
  than replay the same exploit.
- **Eval measures across rounds** (not once): adopt RvB's **TDSR** (true fixes),
  **FDSR** (fake fixes), **SDR** (service disruption — did the patch break the
  app), and attack-coverage/complexity growth. Feeds
  [ADR-0009](0009-ground-truth-source.md) and `EVALUATION.md`.
- **Baseline** = Strix single-pass **and** an ARES single-round ablation, to show
  what iteration adds. Feeds [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md).
- **v1 path unchanged in order, changed in claim:** still get ONE round working
  first (the MVP stepping stone), but a single round alone is baseline-equivalent
  — the project's claim requires the multi-round layer on top. `ITERATION_PLAN.md`
  needs a milestone for the round orchestrator after the single-loop MVP.
- **Docs revised** (2026-11-21): [`ARCHITECTURE.md`](../ARCHITECTURE.md) (iterative
  multi-round loop + orchestrator component), [`ITERATION_PLAN.md`](../ITERATION_PLAN.md)
  (round-orchestrator iteration added; single round = MVP/baseline), and
  [`EVALUATION.md`](../EVALUATION.md) (per-round TDSR/FDSR/SDR + coverage, Strix +
  single-round ablation baselines).
- **Backlog implication:** new work — the round orchestrator, per-round metrics,
  attacker escalation — beyond the current single `run-loop`.

## Open sub-decisions (not settled here)

1. Stop condition and max-round cap (RvB used max_epoch=5, stop after 3 static
   epochs).
2. How the attacker escalates round to round.
3. Whether the v1 demo must show ≥ 2 rounds.
4. Exact TDSR/FDSR/SDR definitions for our targets (feeds ADR-0009).

## Links

- Reference: [Strix](../reference/strix.md) (single-pass baseline), [CAI](../reference/cai.md), RvB in [EVALUATION.md](../EVALUATION.md)
- Decisions: [ADR-0009 ground truth](0009-ground-truth-source.md), [ADR-0005 shell-in-container](0005-tool-execution-model.md), [ADR-0001 foundation](0001-red-agent-foundation.md)
- Docs affected: [ARCHITECTURE.md](../ARCHITECTURE.md), [ITERATION_PLAN.md](../ITERATION_PLAN.md), [EVALUATION.md](../EVALUATION.md)
