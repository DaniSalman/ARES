# Design notes & decision points — adversarial repair loop

These are reconciliations the handoff flags that a **human must settle**
(DECISION_PROCESS.md). An agent drafts options and a recommendation labelled
"lean, not decided"; it never ratifies. Every recommendation below is a lean.

## DP-1 — Does the outer ARTEX planner fit v1, or is it a v2 change?

`openspec/config.yaml` pins v1 as "ONE Red agent + ONE Blue agent (each a single
internal reasoning loop) … SSRF and/or IDOR … Multi-agent splits are a labeled v2
stretch goal." The loop adds an **outer LLM planner** that steers ARTEX (itself a
multi-agent Red system) and the Blue system.

| Option | What | Pros | Cons |
|---|---|---|---|
| **A. Label the loop v2-stretch** *(lean)* | Tag this change `v2-stretch`; keep v1 (single Red + single Blue, SSRF/IDOR) as the shipped baseline | Honest to the config line; doesn't retro-redefine v1; v1 stays demonstrable on its own | The course's headline contribution then lives under v2 |
| B. Amend v1 to include the orchestrator | Edit `config.yaml` to fold the planner into v1 | One milestone | Rewrites a ratified scope line; needs owner sign-off; muddies the baseline comparison |
| C. Defer the loop entirely | Ship only v1; loop later | Lowest risk | Doesn't deliver what the handoff is for |

**Lean:** A. Build the review-first loop as a labelled v2-stretch capability on
top of a still-intact v1, so the P1/P2/L evaluation (handoff §19.2) keeps a clean
single-assessment reference. **Owner decides.**

## DP-2 — Red foundation: ARTEX vs. ADR-0001/0014's SDK ReAct loop

ADR-0001 (as amended by 0014) builds the Red agent as a custom ReAct loop over
LiteLLM; CAI is forbidden. The loop instead reuses **ARTEX** as the Red system
(its own planner/workers) over the pinned HTTP API.

| Option | What | Pros | Cons |
|---|---|---|---|
| **A. ARTEX as the Red system, behind an adapter** *(lean)* | `artex_adapter.py` speaks the pinned ARTEX API; ARES never embeds ARTEX's loop | Reuses the detailed reports/PoCs/retests the handoff depends on (A04); scope guard still fronts every call | ARTEX ≠ the ADR-0001 engine; a new ADR must record this |
| B. Drive ARES's own SDK Red engine in the loop | Keep ADR-0001 engine as Red | No new foundation ADR | Throws away ARTEX's investigation depth the whole design assumes |
| C. Support both behind `RedEngine` | Pluggable | Flexible | 2× adapter surface before either is proven |

**Lean:** A, recorded in a **new ADR** (number assigned after reconciling the
cross-branch ADR numbering — main has 0001–0003; feature branches already use up
to 0020). This change does **not** add `cai-framework` and does not alter the
scope guard. **Owner/Red-area owner decides + ratifies the ADR.**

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
