# Design notes & decision points — adversarial repair loop

These are reconciliations the handoff flags that a **human must settle**
(DECISION_PROCESS.md). An agent drafts options and a recommendation labelled
"lean, not decided"; it never ratifies. Every recommendation below is a lean.

## DP-1 — Is the loop a deferred milestone, or the main goal? — DECIDED

`openspec/config.yaml` pins v1 as "ONE Red agent + ONE Blue agent (each a single
internal reasoning loop) … SSRF and/or IDOR … Multi-agent splits are a labeled v2
stretch goal." The loop adds an **outer LLM planner** that steers ARTEX and the
Blue system.

**Decision (owner, 2026-12-04):** the **review-first Red/Blue loop is a main
implementation goal**; milestone terminology must NOT be used to defer it. The
single-Red/single-Blue design stays as the *evaluation baseline* (the P1 arm,
handoff §19.2), demonstrable on its own — but it is a baseline, not grounds for
labelling the loop "v2-stretch / later". The genuinely later work is the stronger
executed-verification assurance extension (handoff T-series), which is additive on
top of the loop, not a prerequisite in front of it.

Consequence: this change is framed as primary, not stretch. Any wording change to
the v1 line in `openspec/config.yaml` is a separate, explicit owner edit and is
not assumed here; `docs/ARCHITECTURE.md` §7–§8 now describe the baseline-vs-loop
relationship without deferring the loop.

## DP-2 — Red foundation: ARTEX vs. ADR-0001/0014's SDK ReAct loop — DECIDED

ADR-0001 (as amended by 0014) builds the Red agent as a custom ReAct loop over
LiteLLM; CAI is forbidden. The loop instead reuses **ARTEX** as the Red system.

**Decision (owner, 2026-12-04):** Option A — run the real, pinned upstream ARTEX
product (`BaaRai/ARTEX @ e38f58d4…`, AGPL-3.0), preserving its native planner,
workers, graph, memory, reports and chat, connected through
`src/ares/game/artex_adapter.py` over ARTEX's HTTP API. Do **not** substitute the
SDK Red engine in the loop and do **not** build an ARTEX-inspired replacement.
ARTEX runs as a separate process (AGPL/MIT boundary; no vendored source) and
every call is still fronted by the scope guard. Recorded in
[ADR 0022](../../../docs/decisions/0022-artex-as-red-via-adapter.md); pin and
runtime configuration are recorded there. This adds no `cai-framework` and does
not alter the scope guard.

**Variant — still open (owner, 2026-12-04):** two prompt builds of the same
pinned ARTEX are in play, differing only in the editable worker system prompt:
**stock** (the BENCH-006-tested baseline) and the owner's **Tier-1
page-source-inspection** prompt-only fork (ADR 0022 "ARTEX variants";
`HANDOFF-artex-page-source-inspection.md`). Both preserve the whole product;
switching is a DB pointer, not a rebuild. The operational default is **not
decided** — it is selected after the blind stock-vs-Tier-1 comparison plus a
no-regression check. The adapter therefore records the active variant as a run
parameter and hard-wires neither; this is a run-config choice, not a DP that
blocks R02/R03.

## DP-3 — Status model: one flag vs. four axes

The handoff is emphatic (§6.3, §2.4, §9.6): native agent verdict, planner review,
recorded execution evidence, and independent verification are **different claims**.
`contracts.py` therefore models them as four separate, independently-set fields
with invariants (a review can't set `confirmed`; `confirmed` needs executed
evidence; `verified_accepted` needs a confirmation + gates). This is a pure
structural decision (no measurable trade-off) and is implemented in R01; the only
realistic alternative — a single `status` enum — is rejected because it is exactly
the collapse the handoff forbids and that AGENTS.md rule #2 exists to prevent.

## Open numbering/vault note
`docs/DECISIONS.md` and most ADRs live on unmerged branches; main carries only
0001–0003. Before this change merges, the new ADR(s) for DP-1/DP-2 must be
numbered against the reconciled vault, not guessed. Flagged, not resolved here.
