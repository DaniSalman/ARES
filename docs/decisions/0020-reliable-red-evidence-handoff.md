---
id: ADR-0020
title: "Reliable Red→confirmer evidence handoff: usable submissions, precise feedback, bounded correction"
status: accepted   # proposed | evaluating | accepted | rejected | superseded
date: "2026-12-02"
deciders: [Dani Salman]
area: [red]
prs: []
issues: []
benchmarks: [BENCH-004, BENCH-005]
supersedes:
superseded_by:
---

# ADR-0020 — Reliable Red→confirmer evidence handoff

> **Status: accepted (2026-12-02).** The maintainer completed the teammate review — a five-point
> tightening plus the active-finding-evidence note, all folded in — and ratified implementation in
> session. Per [CLAUDE.md](../../CLAUDE.md) rule #3 the agent recorded this decision and did **not**
> ratify or merge on the maintainer's behalf. It is implemented by the specs-first OpenSpec change
> [`reliable-red-evidence-handoff`](../../openspec/changes/reliable-red-evidence-handoff/proposal.md);
> merging the PR stays a human step.

> **Builds on** [ADR-0019](0019-independent-scoring-validation.md) (the confirmer is a validated
> independent scorer) and [ADR-0018](0018-contact-evidence-ladder.md) (the evidence ladder). It does
> **not** change the confirmer's intrinsic cross-identity method or its sole ownership of the
> `confirmed` verdict (rule #2); it repairs the handoff that *feeds* the confirmer.

## Decision point

[BENCH-004](../benchmarks/BENCH-004-independent-scoring-validation.md) §3 recorded the autonomous
run producing **0 confirmed** findings against a **real, confirmable** IDOR (§2). The confirmer was
right to hold: the agent's submissions were **unusable** — `compare_pointer` carried a request
**path** (`/rest/basket/1`) instead of a response-body **selector**, and the `victim` named an
account **outside** the provisioned identity set. The system gave the model no precise reason and no
chance to correct within the run.

So the decision is **how to make the Red→confirmer evidence handoff reliable** — a usable
submission from Red's actual observations, a precise reason when it is not usable, and a bounded
correction — **while keeping the confirmer's verdict independent** and scope structural. Seven
sub-decisions follow; the full tables and evidence are in
[design.md](../../openspec/changes/reliable-red-evidence-handoff/design.md).

## Evaluation criteria

In priority order (DECISION_PROCESS.md): **scope safety → correctness of confirmation (the confirmer
stays independent) → what the grader can inspect → effort before the deadline → speed/cost.**

## Evidence

Verified against the **deployed** code (not just the handoff docs), 6/6 defects reproduced from
synthetic inputs — path-shaped selector, victim outside the set, indistinguishable held verdicts,
unknown HTTP identity sent as silent anonymous, selector cannot index arrays yet is called a "JSON
pointer", and token-substring identity matching. The `/document` submission default, the
`CustomReActEngine` stop-after-first-finding, and the digest evicting the identity briefing are
confirmed by reading `src/ares/red/{sdk_engine,engine,confirm,http_tool}.py` and `graph/digest.py`.
Baseline green: **210 passed**, ruff clean, 9 OpenSpec changes valid, `ares score-check` 6/6.
Details and citations: design.md §Evidence.

## Sub-decisions and current leans (none decided)

| # | Decision point | Lean (not decided) | Rejected alternatives |
|---|---|---|---|
| DP1 | Where does preflight live; who owns the verdict? | Preflight in the submission path; the confirmer stays independent and never sees preflight's framing | Fold preflight into `confirm()`; confirmer-only diagnostics |
| DP2 | `compare_pointer` default + selector syntax | Remove the default for new submissions; require an explicit selector; keep whole-body (`None`) compat; extend the one resolver to index arrays and document the supported subset (no "full JSON Pointer" claim) | Default to `None`; full RFC 6901 now; keep `/document` |
| DP3 | Identity resolution + failure semantics | One shared resolver; new submissions need canonical labels; unknown/ambiguous → explicit stable-reason error; unknown non-empty HTTP label errors **before** dispatch; empty = anon; tolerant only on the documented legacy path | Keep the two lax resolvers; strict-everywhere (breaks saved findings) |
| DP4 | Keep the contract in front of the model after eviction | Put identity labels + field contract + path-vs-selector rule into `build_prompt` (always-sent system message); optional short contract line in the digest | Digest-only re-injection; pin the briefing message |
| DP5 | Correction within budget + the custom-engine stop | **Both** engines correct (replace the custom engine's `break` with continue-to-budget); identical submission = normalized (`object_path`,`attacker`,`victim`,`compare_pointer`,`vuln_class`); cap identical invalids at **2**; progress = a changed field or a cleared check; **no-progress guard** of **3** stops further submissions; link attempts, count a flaw once (numbers are tunable leans) | SDK-only fix; unbounded retries |
| DP6 | Preserve the evidence the selector resolves against, and associate it | Smallest bounded run-local store, each observation keyed by run/task, path, identity, exchange id, status, order; preflight resolves against the latest observation matching the submission's (path, identity); **never-observed** selector is non-blocking (`selector_unobserved`, proceed to fresh replay), **recorded-but-absent** is a blocking hold (`selector_unresolved`) | Raise the body cap; syntax-only preflight; unkeyed store (wrong-account/stale resolution) |
| DP7 | Ownership as an **enforced** prerequisite | Three-part inspectable relationship — trusted owner metadata (run config) + the resource's own owner value (selected) + a distinct attacker; unavailable/failed → hold `ownership_unestablished`, which **prevents promotion** to confirmed (confirmer keeps final authority but can only be held back) | Trust "both accounts saw the same body" (shared-catalogue false positive); a model-written ownership field |
| DP8 | How the confirmer surfaces *why* it held | The **single deciding replay** returns a structured reason + safe observations (criteria unchanged, return type enriched, back-compat wrappers); no second replay | A second explain-only replay (state can drift); infer from preflight only (can't see a fresh-replay failure) |

## Benchmark needed?

**Two claims, two bars** (review feedback, point 5):

- **Machinery / contract correctness** — a valid submission confirms, a malformed one can be
  repaired, and the ownership/selector/identity gates behave — is decided by **deterministic**
  regression tests (the required positive, the invalid→corrected case, and the sequential
  two-mistake repair), with `ares score-check` kept as the scorer-regression baseline. **No
  agent-quality benchmark is needed** for this.
- **That the real Red model now collects and submits better evidence** is an **agent-quality**
  claim. Per [DECISION_PROCESS.md](../DECISION_PROCESS.md) (options that differ on agent quality →
  benchmark: same targets, same model, several runs), and because the prompt/context (DP4) and
  retry (DP5) choices change agent quality, this claim **requires** repeated comparable autonomous
  lab runs, before vs. after, reporting usable submissions, invalid-by-reason, repairs
  attempted/succeeded, independently confirmed replays, and held-by-reason. Planned as
  [BENCH-005](../benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md); **separately
  authorized**, not run in this change. A provider HTTP 400 makes a trial **incomplete**, never a
  verdict on the fix, and the deterministic result must not be presented as the agent-quality one.

## Current lean (not a decision)

Adopt DP1–DP8 as above: one shared contract and resolver, explicit identity failure, preflight that
feeds precise feedback without touching the verdict, an **enforced ownership prerequisite** that
prevents promotion, a **bounded correction loop with defined caps**, a durable in-context contract,
bounded+associated evidence preservation, and **replay diagnostics from the single deciding replay**.
This is the smallest set that turns BENCH-004's held submissions into confirmable ones **without**
weakening scope or the confirmer's independence — and it is paired with BENCH-005 before any claim
that the autonomous agent actually improved.

## Decision

**Accepted 2026-12-02 by the Red-area maintainer (Dani Salman).** After the recorded teammate
review — the five tightenings (enforced ownership prerequisite; replay reasons from the single
deciding replay; keyed evidence association + never-observed semantics; the concrete repair-loop
policy; and splitting machinery correctness from the agent-quality claim) and the active-finding
evidence-retention note — all DP1–DP8 leans are adopted as written, including the tunable caps
(identical-submission cap 2, no-progress guard 3). Implementation proceeds against
[tasks.md](../../openspec/changes/reliable-red-evidence-handoff/tasks.md); a human merges the PR and
runs the separately-authorized BENCH-005 before any agent-quality claim.

## Consequences

- The confirmer keeps sole, independent ownership of `confirmed` (rule #2): preflight **never
  confirms**. But preflight is not merely advisory — a failed hard prerequisite (unknown identity,
  missing/unresolved selector, `ownership_unestablished`) **blocks promotion** to confirmed. The
  confirmer can only ever be held back, never pushed to confirm. Scope stays structural at the
  allowlist, checked before any network I/O; `http_request` stays read-only (RoE §4). Rejecting
  unknown identities, enforcing ownership, and preserving evidence only **narrow** behavior.
- Ownership now requires trusted owner metadata in run config (safe metadata, never a credential);
  a run without it holds `ownership_unestablished` rather than confirming on a shared-body match.
- The confirmer's `replay()`/`confirm()` return types grow a structured reason (criteria
  unchanged); back-compat wrappers keep boolean/verdict callers and existing tests working.
- Held, rejected, or malformed submissions create **no** effect-verified graph coverage.
- A new preflight/feedback layer must stay in sync with the confirmer — mitigated by sharing one
  resolver and one contract definition, and by the deterministic tests.
- **Out of scope / separate changes:** the reasoning-model HTTP 400 on the graph-digest path (a
  separate dependency; root cause still to be verified — this change must not claim to fix it); the
  engine A/B on confirmed verdicts (digest delivery); any write-effect exploitation (RoE §7
  amendment); a wider credential-storage migration beyond auditing this change's new records.
- **Would make us revisit:** a target needing escaped selector keys (reopens DP2→RFC 6901); a
  real-model trial showing the model still cannot follow the contract (reopens DP4/DP5 guidance).

## Links

- Components: [Red engine](components/red-engine.md) · [Findings schema](components/findings-schema.md) · [HTTP client](components/http-client.md)
- Related decisions: [ADR-0019](0019-independent-scoring-validation.md) · [ADR-0018](0018-contact-evidence-ladder.md) · [ADR-0015](0015-intentest-fact-intent-dag.md) · [ADR-0014](0014-red-loop-substrate-sdk.md)
- Benchmarks: [BENCH-004](../benchmarks/BENCH-004-independent-scoring-validation.md) · [BENCH-005](../benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md) (planned)
- OpenSpec change: [reliable-red-evidence-handoff](../../openspec/changes/reliable-red-evidence-handoff/proposal.md)
- PRs / issues:
