# Add the adversarial repair loop (review-first profile, R01–R09)

> AUTHORIZATION & SCOPE (restated per AGENTS.md §8): this is benign, local work
> for ARES (EECE 503P, AUB). The loop drives ARTEX (Red) and the implemented Blue
> system ONLY against the hosts in `docs/RULES_OF_ENGAGEMENT.md` (default:
> localhost / 127.0.0.1 / ::1 / juice-shop.local), enforced structurally by
> `src/ares/scope`. This change does NOT weaken, bypass, or alter scope
> semantics, adds no host/port/target to the allowlist, and honours rule #2: a
> vuln is "confirmed" only via an executed PoC with an observable side effect. An
> LLM review is `review_accepted`, never `confirmed`.

Exploration source: [`docs/research/ares-adversarial-loop-implementation-handoff.md`](../../../docs/research/ares-adversarial-loop-implementation-handoff.md)
(the "final design and implementation handoff"). This proposal records its
**active first version** — section 2.4, the *independent report reviewer* profile
— as the thing we build now. The stronger executed-verification extension
(handoff T-series) is explicitly deferred.

## Why

`origin/main` has Ibrahim's operator console, review models, hardened PR
publisher and the full Blue eval machinery (`src/ares/app/`, `src/ares/eval/blue/`),
plus the PR #89 evidence-guidance helper. Samer's deterministic game controller
(`src/ares/game/` on `orchestrator/story/game-loop`) is not yet on main. Neither
branch runs a real adaptive loop: `app/orchestrator.py` still starts the scripted
`ScenarioRunner`, Red is `OfflineRedEngine`, and the #89 helper is a human-review
ranking aid that receives no reports, diffs, or tool interface (handoff §3.4).

The gap is a **real planner-reviewed agent loop**: bounded ARTEX discovery →
independent planner review of findings → warranted clarification → real Blue
repair → planner review of the actual diff → candidate build/deploy → ARTEX repair
challenge → planner review and continuation/retry → cumulative source → an
honestly-qualified review package. This change builds that loop on the
single-controller design (handoff §4.3), reusing — not replacing — Ibrahim's and
Samer's work.

## What Changes

A new `src/ares/game/` package (the single execution implementation; Samer's loop
is ported in, not run beside a second orchestrator):

- `contracts.py` — shared identities, the active-profile enum, the planner action
  vocabulary, and the **four separate status axes** (native agent verdict /
  planner review / recorded execution evidence / independent verification) that
  must never collapse into one "fixed" flag. (R01)
- `journal.py`, `budget.py`, `gitlayer.py`, `deployments.py` — one state writer,
  reservations/settlement, accepted-vs-provisional source lineage, deployment
  identity. Adapts Samer's primitives. (R02)
- `artex_adapter.py` — launch/poll/close version-bound ARTEX tasks; import
  reports/PoCs/evidence and native status over the pinned ARTEX HTTP API. (R03)
- `planner.py` — the outer LLM reviewer: reads original material, emits
  `accept_for_blue` / `ask_artex` / `hold` / `decline_for_repair` (and the Blue
  review decisions) with evidence refs, assumptions, and concrete questions. (R04)
- targeted ARTEX clarification via the task main agent (R05); lossless Blue
  adapter over `BlueSystem.remediate` with a clarification/revision seam (R06);
  candidate build/deploy + ARTEX challenge + rollback/`review_selected`
  continuation (R07); cumulative rounds, journal-driven console events, and the
  evidence-bound publication package through Ibrahim's publisher (R08); a
  first-version demonstration + failure-mode tests (R09).

## Scope boundary

- **In scope (this change):** the review-first loop, R01–R09. An LLM review
  yields `review_accepted` / `review_selected`, never `confirmed` /
  `verified_fixed`.
- **Out of scope (deferred to the T-series extension):** independent executed
  effect/property confirmation, the full protected gate matrix, causal
  attribution, sealed evaluation, and any `verified_accepted` claim. Also out:
  changes to `src/ares/scope/`, `docs/RULES_OF_ENGAGEMENT.md`, and the allowlist.
- **Primary, not deferred (owner, 2026-12-04):** the review-first Red/Blue loop
  is a **main implementation goal**; milestone terminology is not used to defer
  it (design.md DP-1). The single-Red/single-Blue `openspec/config.yaml` v1 line
  stays as the evaluation *baseline* (P1), not as grounds to label the loop
  "later". Any wording change to that config line is a separate explicit owner
  edit, not assumed here.
- **Red = ARTEX via adapter (owner, 2026-12-04; [ADR 0022](../../../docs/decisions/0022-artex-as-red-via-adapter.md)):**
  the real, pinned upstream ARTEX product (`BaaRai/ARTEX @ e38f58d4…`, AGPL-3.0)
  is preserved whole and connected over its HTTP API; ARES does not substitute
  its SDK engine in the loop or reimplement ARTEX, and does not vendor ARTEX
  source (AGPL/MIT boundary).

## How scope still constrains this (AGENTS.md §8 / config rule)

Every external action (ARTEX task create/chat/retest, Blue remediate, candidate
build/deploy, PR publish) is emitted by the planner as a checked structured
proposal and executed only by the controller, which validates target/action/phase
against the existing `src/ares/scope` guard before anything reaches a socket. The
planner has no shell, no arbitrary API, and no allowlist write. Model text can
never move a finding to `confirmed` or widen scope.

## Impact

- New: `src/ares/game/` package, `tests/game/`, this OpenSpec change.
- Reused unchanged: `src/ares/app/` console/publisher/review, `src/ares/eval/blue/`
  Blue machinery, `src/ares/scope/` guard.
- Ported with provenance: Samer's `gitlayer`/`verifier`/loop primitives.
- No change to `src/ares/scope/`, `docs/RULES_OF_ENGAGEMENT.md`, or the allowlist.
