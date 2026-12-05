# Proposal

> **Status: planning artifacts for review (not approved).** Per
> [CLAUDE.md](../../../CLAUDE.md) rule #3 and [AGENTS.md](../../../AGENTS.md) §8, this change is
> drafted with evaluated alternatives in [design.md](design.md) and a **proposed** decision record
> ([ADR-0020](../../../docs/decisions/0020-reliable-red-evidence-handoff.md)). No product code is
> changed until the ADR is accepted and a teammate reviews. Every design recommendation is a
> **lean, not decided**.

## Why

ARES's independent confirmer (rule #2 — the model proposes, the system proves) is trustworthy on
frozen cases ([BENCH-004](../../../docs/benchmarks/BENCH-004-independent-scoring-validation.md) §1,
[ADR-0019](../../../docs/decisions/0019-independent-scoring-validation.md)). But in the autonomous
live run (BENCH-004 §3) the agent **never reached a confirmed finding** — not because the IDOR was
unreal (BENCH-004 §2 confirms it with a well-formed PoC) but because the **evidence handoff from
Red to the confirmer is broken**:

- Both emitted PoCs put a **request path** (`/rest/basket/1`, `/rest/basket/27`) in
  `compare_pointer`, which is a **selector into the response body**. A path-shaped selector
  resolves to nothing, so there is no object to compare.
- Both named a **victim outside the provisioned identity set** (`admin@juice-sh.op`, `admin`), so
  the replay resolver returns `None` and aborts.

The confirmer correctly **held** both — doing its job. The gap is that Red could not turn its
**actual observations** into a **usable** submission, and the system gave it no precise reason and
no chance to correct within the run. Reproduced from synthetic inputs against the live code (see
[design.md](design.md) §Evidence), today:

- the SDK submission tool defaults `compare_pointer` to `/document` (an endpoint-shaped string that
  resolves to nothing on most bodies);
- submission feedback is only `verdict=<value>` — an unresolved selector and an unknown victim come
  back **identically** as `needs_validation`, so the model cannot tell what to fix;
- an unknown non-empty HTTP identity label resolves to `None` and is sent as an **anonymous**
  request (silent, not an error);
- the custom engine **stops after its first emitted finding** (no correction);
- the selector resolver cannot index arrays yet is advertised as a "JSON pointer"; and
- after the recent-message window scrolls past, the SDK digest can **drop the identity briefing**,
  so the contract the model needs is no longer in front of it.

## What Changes

- **One evidence contract, one resolver.** Define `object_path` (request path), `compare_pointer`
  (response-body selector), `attacker`/`victim` (exact provisioned labels),
  `reproduction_vector` and `observed_side_effect` once, and use that definition in the tool
  schema, the model instructions, preflight, and the confirmer. Remove the endpoint-shaped default
  from the **new** submission flow; require an explicit selector; keep whole-body comparison as the
  documented compatibility path for older saved findings. Use **one** selector resolver for
  preflight and confirmation, and describe its supported syntax honestly (no "full JSON Pointer"
  claim unless escapes are implemented and tested).
- **Canonical identity resolution with explicit failure.** One shared resolver; `attacker` and
  `victim` must be two distinct provisioned labels; an unknown or ambiguous reference fails with a
  stable reason that lists the available labels (no credential). An unknown non-empty HTTP probe
  label errors **before** any request; empty stays intentional-anonymous.
- **An enforced ownership prerequisite.** Ownership is established from an **inspectable** relation
  — trusted owner metadata (run config) + the resource's own owner value (selected by the pointer)
  + a distinct attacker — never from two accounts merely seeing the same body (which a shared
  authenticated catalogue would satisfy). If it cannot be established the submission is held
  `ownership_unestablished`, which **prevents promotion** to confirmed. The confirmer keeps final
  authority but can only be held back, never pushed to confirm.
- **A preflight that checks a submission before replay** (distinct identities, the `object_path`
  contract, selector present where required, and — against the **observed parsed evidence keyed to
  the matching identity/path** — whether the selector resolves). A never-observed selector is
  non-blocking (`selector_unobserved`, proceed to the fresh replay); a recorded-but-absent one is a
  blocking hold (`selector_unresolved`). Preflight never confirms; the confirmer still independently
  replays and owns the verdict.
- **Structured feedback and bounded correction.** The verdict taxonomy is unchanged; each held or
  rejected submission also carries a **stable reason code** and the affected field (safe facts
  only, no credential), retained in the run's audit history. Crucially, a held *replay* (attacker
  denied, values differ, control inconclusive) carries its reason from the **same** replay that
  decided the verdict — no second replay. A malformed submission no longer ends the run on **either
  engine**: Red reads the diagnostic and corrects within budget. Identical invalid submissions are
  capped (lean: 2) and a no-progress guard (lean: 3) stops churn, so they cannot burn the budget;
  attempts and corrections are linked, and several attempts at one flaw do not inflate the
  unique-vulnerability count.
- **Keep the contract in front of the model.** The authorized target/objective, the provisioned
  identity labels, the field definitions, the path-vs-selector distinction, and the
  ground-in-observations rule are present on **every** relevant model call, surviving context
  eviction. Credentials stay out of the model context (labels + safe metadata only).
- **Preserve the evidence the selector needs.** The truncated model-facing display is not relied on
  as complete parsed evidence; a bounded run-local store (keyed by run/path/identity/exchange)
  preserves what the selector resolves against, with only a redacted view to the model and shared
  reports. New exports/graph records are audited for accidental credential serialization. And an
  **active** finding's evidence stays **retrievable through the graph** — anchored to the finding —
  after both the transcript tail and the digest's newest-N fact window have advanced past it; the
  bounded store does not evict it while the finding is live.

## Capabilities

### New Capabilities
- `red-evidence-handoff`: the contract and mechanism by which Red turns its observations into a
  usable replay plan, is told precisely when a submission is not usable, and can correct it within
  budget — while the confirmer keeps sole, independent ownership of the `confirmed` verdict.

## Impact

- **Code (on approval):** `src/ares/findings.py` (field docs; optional diagnostic/attempt
  representation), `src/ares/red/confirm.py` (shared resolver + selector; preflight helpers;
  unchanged verdict semantics), `src/ares/red/http_tool.py` (reject unknown identity before
  dispatch; evidence preservation), `src/ares/red/sdk_engine.py` (submission tool: explicit
  selector, structured feedback, correction; durable contract in the system prompt / digest;
  canonical resolver; enforced ownership; replay-reason plumbing), `src/ares/red/engine.py`
  (`CustomReActEngine` correction loop — now in scope, its `break` replaced with continue-to-budget),
  `src/ares/red/graph/*` (keep held/invalid off effect-verified coverage; audit records). No change
  to `GuardedRunner` / `ScopeGuard` / the allowlist. A small amount of **trusted run config** gains
  per-identity owner metadata (safe metadata, never a credential).
- **Decision record:** [ADR-0020](../../../docs/decisions/0020-reliable-red-evidence-handoff.md)
  (**proposed**), with the eight decision points and alternatives in [design.md](design.md).
  `docs/DECISIONS.md` updated.
- **Tests (machinery):** deterministic regression tests driving `SdkReActEngine.run` through normal
  context assembly and the real confirmer over frozen/`MockTransport` fixtures — a valid-handoff
  positive, a BENCH-004-shaped invalid→corrected case, and a **sequential two-mistake repair** (fix
  the victim, then the selector) — plus the edge cases in [tasks.md](tasks.md). The six-case
  `ares score-check` suite is kept as a regression baseline.
- **Benchmark (agent quality):** the claim that the *real* model now submits better evidence is an
  agent-quality claim and is **not** established by the deterministic tests. It requires repeated
  comparable autonomous lab runs, planned as
  [BENCH-005](../../../docs/benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md)
  (separately authorized, not run in this change).
- **Scope / RoE.** This change touches the Red agent's tool access (the submission and HTTP-probe
  tools) but does **not** widen it: scope stays **structural** at the `GuardedRunner` / `ScopeGuard`
  allowlist, checked before any network I/O, and `http_request` stays read-only by default
  (RoE §4). Rejecting an unknown identity and preserving evidence only **narrow** what can happen.
  Credentials remain label-only in the model context and out of exports/graph records.

This is **v1** (one Red agent, broken access control / IDOR, the pinned practice app). **Out of
scope:** the reasoning-model HTTP 400 on the graph-digest path (a **separate** dependency whose root
cause is still to be verified — this change must not claim to resolve it); any write-effect
exploitation (RoE §4; an RoE §7 amendment for a resettable/owned target would be its own change); a
wider migration of existing credential storage beyond auditing this change's new records; and the
engine A/B that rests on confirmed verdicts (digest-delivery change). Each stays in its own change.
