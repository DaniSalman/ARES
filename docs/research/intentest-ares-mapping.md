# Implementing Intentest's Fact-Intent DAG in ARES — a grounded mapping

**Status: analysis and recommendation, NOT a decision.** Per `CLAUDE.md` rule 3, nothing
here is adopted. This document is the *input* to a future ADR (with evaluated alternatives
and a benchmark) and to the decision vault. It may recommend; it does not ratify.

**Sources.**
- The paper: Wang et al., *Staying on the Attack Path: Structured State for Long-Horizon
  Automated Penetration Testing* (Intentest), arXiv:2609.07344v2. Full deep-dive with page
  citations: [`docs/research/literature/intentest-deep-dive.md`](literature/intentest-deep-dive.md).
- Our code (read in full for this analysis): `src/ares/red/graph/` (`types.py`, `states.py`,
  `identity.py`, `lineage.py`, `store.py`) and the loop in `src/ares/red/engine.py` /
  `sdk_engine.py`.

Every claim about our code below is anchored to a file; every claim about the paper to a
`PAGE N` marker in the deep-dive. This is written to the user's "measured facts" standard.

---

## 0. The one thing to take away first (from the ablation)

Intentest's RQ3 ablation (deep-dive §6.4, PAGE 11) removes **only** the intent
retrieval/prediction module and keeps the DAG + scheduler. Result: the **set of solvable
tasks does not change** — only efficiency drops (successful-task rounds rise ~33% medium,
~48% hard). The paper states the division of labour plainly (PAGE 14): **the DAG decides
whether the agent can sustain long-horizon reasoning at all; the intent graph only decides
how efficiently it explores.**

That single finding sets ARES's priority order. The expensive, exotic parts of the paper
(the offline MITRE-ATT&CK intent graph, embeddings, subgraph isomorphism, the five-stage
retrieval) are an **efficiency** layer. The part that actually makes long-horizon runs
*work* — externalising state onto the DAG, the fact→intent→fact cycle, and the
precondition invariant — is comparatively small and is where ARES should invest first.

---

## 1. Structural correspondence (measured, side by side)

| Intentest construct | ARES today | Status |
|---|---|---|
| **Fact node** — immutable, *verified by execution* (PAGE 4) | `fact` node; state `{active, dismissed, origin}`, confidence `{observed, inferred}` (`types.py`, `states.py`) | **Partial.** ARES also admits `inferred` facts (reasoned, not executed); Intentest facts are *strictly* execution-verified. This gap matters for the precondition (§3.2). |
| **Intent node** + 4-state FSM `CREATED→CLAIMED→CONCLUDED→COMPLETED` (PAGE 4-5) | `intent` node; richer FSM `{open, running, paused, done, blocked, exhausted, stopped, deleted}` (`states.py`) | **Present, richer.** ARES has no claim/lease events — those are multi-worker concerns (§4). |
| **Goal** (macro end state) (PAGE 4) | `goal` node; `{open, met, abandoned}` | **Present.** |
| **Action** (concrete command) (PAGE 4) | the `run_command` loop action / trajectory `Step` (`engine.py`) | Present as a loop action, **not a graph node** (by design — fine). |
| **front edge** fact→intent (triggers/constrains) (PAGE 4) | `derived_from`, parent `fact`/`finding` → child intent (`lineage.py:17`, `store.py:540` `justifying_facts`) | **Present — this *is* the front edge.** |
| **back edge** intent→fact (belief update: a verified intent writes a *new* fact) (PAGE 4) | — nothing — `EdgeRelation = {spawns, derived_from, yields, proves}` (`types.py:53`) | **MISSING.** This is the engine of the whole cycle. See G1. |
| **intent-source** bridge — one intent jointly triggered by *several* predecessor facts (hypergraph) (PAGE 4) | several `derived_from` edges into one intent (`store.py` allows many-in) | **Present implicitly.** No dedicated table needed; many front edges = the same semantics. |
| **Precondition validation** — an intent may be *written only if* triggered by already-verified facts (PAGE 6-7) | not enforced: `add_node(INTENT)` needs no edge; `validate_edge` constrains only `derived_from` (`store.py:250`, `lineage.py:42`) | **MISSING.** The hard enforcement + anti-injection layer. See G2. |
| **`prompt` table** — async human/expert tactical guidance (PAGE 4) | `hint` node; `{active, consumed}` (`states.py`) | **Present — clean match.** Hints are ARES's expert-intervention channel. |
| **`project` table** — macro-task lifecycle + exclusive lease (PAGE 4) | `task_id` string + a `begin` node; no first-class project row | **Partial** (already noted as deferred in the QA audit). |
| **`scope` table** — project-unique entity allocation (PAGE 4) | asset graph dedup + `asset_tasks` back-ref (`store.py:74`) | **Partial analogue.** |
| **Belief state `b_t` externalised** (PAGE 4) | the exploration graph as a whole | Conceptually present. |
| **Runtime attack graph `G_a`** (physical topology, verified) (PAGE 7) | the global **asset graph** (typed, deduped) | **Present** — ARES's asset graph is a `G_a`-shaped artifact. |
| **Offline intent graph `G_o`** (MITRE ATT&CK) + **merged graph** (PAGE 7) | — nothing — | **MISSING** (efficiency layer). See G4. |
| **5-stage retrieval** (Alg 2) + **intent-bridge** digest (Alg 3, θ=0.3, StripMeta) (PAGE 7-8) | — nothing; and the loop never reads the graph back — | **MISSING.** The digest half is core (G3); the 5-stage part is efficiency (G4). |
| **Scheduler / load-balance / degradation** (Alg 1) (PAGE 5-6) | single loop bounded by `max_steps` (`engine.py`, `sdk_engine.py`) | **Out of scope for single-worker v1** (§4). |
| (no separate finding tier; *goal-hit = COMPLETED*) | `finding` + confirmer verdict `{needs_validation, confirmed, rejected}` + `yields`/`proves` (`findings.py`, `confirm.py`) | **ARES is stricter** (rule #2). Keep — do not regress. See §5. |

**The biggest surprise from reading our own code:** the `Store` is a complete, well-guarded
DAG data layer, **but the running loop does not use it.** Both `CustomReActEngine` and
`SdkReActEngine` feed the model the full `messages` transcript each round and never touch
`Store` (`engine.py:197-219`, `sdk_engine.py:160-193`). So ARES has the memory substrate and
the problem Intentest solves (context forgetting / intent drift) sitting side by side,
unconnected. That is the headline integration opportunity, not a missing data structure.

---

## 2. Where ARES already *agrees* with the paper (no work needed)

Worth stating, because it means the design is on the right track and these need no change:

- **Fact immutability + confidence kept separate from lifecycle state.** Our recent QA fix
  (F1) decoupled fact `state {active, dismissed, origin}` from `confidence {observed,
  inferred}`. Intentest does exactly this split (state vs. the observed/inferred attribute),
  deep-dive §2.1. Already aligned.
- **`origin` facts = Intentest's seed/start facts.** Our protected, terminal `origin` state
  is the "Bootstrap task seeds the start+end facts" concept (PAGE 5). Already aligned.
- **`hint` node = `prompt` table.** The async expert-guidance channel exists on both sides.
- **Runtime physical graph vs. (future) knowledge graph split.** Our asset graph is a `G_a`;
  the paper validates keeping the live physical graph separate from any offline knowledge
  graph (PAGE 7). Our dual-graph instinct matches theirs.
- **"Verified = executed" discipline.** Intentest: "every new fact must be verified by
  execution before it enters the graph" (PAGE 7). ARES's rule #2 (confirmed = executed PoC)
  is the same instinct, applied even more strictly to findings.

---

## 3. Tier 1 — the core to adopt first (makes long-horizon runs *work*)

These three, together, realise the paper's actual contribution in ARES. They are small-to-
medium and sit squarely inside ARES's existing guard philosophy.

### G1 — Add the back edge: `intent → fact` (belief update)

- **Paper:** back edges `E_{i→f}` — when an intent is verified it writes a **new** fact;
  "each back edge that writes a new fact is equivalent to updating `b_t`" (PAGE 4). This is
  what closes the `facts → intents → facts` cycle (PAGE 4). Facts are always *new* nodes, so
  the graph stays acyclic by append-only construction (deep-dive §2.4, `[inferred]`).
- **ARES today:** `record_fact` (`store.py:322`) mints a fact with **no link to the intent
  that produced it**. There is no relation for it — `EdgeRelation` has no intent→fact member.
- **Sketch:** add an `EdgeRelation` (candidate names `produces` or `observes`); extend
  `validate_edge` so this relation's parent must be an `intent` and child a `fact`; thread an
  optional `source_intent_id` through `record_fact` to draw the edge in the same transaction.
  Keep the append-only invariant (a back edge always targets a *newly created* fact) so the
  DAG cannot gain a cycle — matching the paper.
- **Effort:** small. **Risk:** low (additive; existing edges unchanged). **ARES fit:** pure
  lineage-core guard; lives beside the rules we already have.

### G2 — Enforce the precondition: no intent without a verified predecessor fact

- **Paper (the hard enforcement layer, PAGE 6-7):** "an intent can be written into the intent
  table only if it is triggered by already verified fact nodes." This is what rejects
  hallucinated and **prompt-injected** intents ("destructive intent" embedded in a payload or
  log) — it applies to *all* retrieval stages, including the LLM's Stage-5 output (PAGE 7).
  The recommender proposes; the DAG authorises (PAGE 8).
- **ARES today:** nothing enforces it. `add_node(task_id, NodeKind.INTENT)` (`store.py:250`)
  needs no edge; `validate_edge` only constrains `derived_from`. An ungrounded intent is
  legal.
- **Why this is the highest-value idea for ARES specifically:** it is a *structural* control
  against acting on model-invented or injected intent — the same shape as ARES's rule #1
  (structural scope enforcement at the tool layer) and a direct complement to the
  `GuardedRunner`. It turns "the LLM said so" into "a verified fact justifies it," which is
  the ARES thesis.
- **Decision point (for the ADR — two viable designs):**
  - **(a) Enforce at creation.** A new API `open_intent(task_id, justified_by=[fact_ids],
    …)` that requires ≥1 qualifying fact and writes the node **and** its front edges
    atomically, else raises `IllegalEdge`/a new `UngroundedIntent`. Bare `add_node` stays for
    `begin`/`goal`/`hint` only.
  - **(b) Enforce at authorization.** Allow a drafted intent node, but block the
    `open → running` transition (`set_state`, `store.py:413`) unless ≥1 justifying fact
    exists. This mirrors the paper's "recommender proposes (soft) / DAG authorises (hard)"
    separation more literally and lets a planner sketch before grounding.
  - **Nuance to settle:** does an `inferred` fact satisfy the precondition? Intentest facts
    are *all* execution-verified, so strictly the answer is no. **Recommendation:** require ≥1
    fact with confidence `observed` **or** state `origin` (or a `confirmed` finding) — so a
    chain of pure inference cannot self-authorise execution. Keeping `inferred` facts as a
    legitimate ARES concept but excluding them from *authorising* intents preserves both the
    feature and the anti-hallucination guarantee.
- **Effort:** small-to-medium. **Risk:** low-to-medium (changes how the loop creates intents).
  **ARES fit:** very strong — this is a safety/scope control, not just a modelling nicety.

### G3 — Wire the graph into the loop and feed a compact digest (the context-forgetting fix)

- **Paper:** the loop does **not** feed the raw transcript. After a successful Explore, the
  intent-bridge injects a small, StripMeta'd **three-block** digest — *recommended next
  action / supporting evidence chain / current project context (goal, phase, latest fact
  clusters, pending intents)* — gated by cosine ≥ 0.3 (Alg 3, PAGE 7-8). The DAG is the
  memory; the context window holds a digest of it.
- **ARES today:** both engines pass the whole `messages` history every round and never read
  `Store`. This is precisely the `context forgetting` setup the paper describes.
- **Sketch (note: the 5-stage retrieval is *not* required here — the ablation says that part
  is efficiency-only):**
  1. During the loop, persist state as it is produced: each observation → `record_fact`
     (with the G1 back edge to the probing intent); each planned probe → a grounded intent
     (G2); each proven issue → `record_finding` (unchanged, keeps the confirmer).
  2. Add a `graph_digest(task_id)` builder that emits a small, fixed-shape context: the open
     `goal`, the `active`/`origin` facts (the evidence chain), open/pending `intents`, and
     active `hints` — the ARES analogue of the three blocks.
  3. Assemble each round's model input from that digest (optionally plus a short recent-
     transcript tail), instead of the unbounded transcript.
- **Effort:** medium-to-large (touches the engine + the model seam + a digest builder).
  **Risk:** medium. **Decision point:** digest-only vs. digest + bounded recent tail; and how
  to cap size. This is the single most valuable change and the one that actually delivers the
  paper's result in ARES.

**Why these three and in this order:** G1 and G2 are cheap and make the graph *causally
sound* (every fact knows the intent that produced it; every intent is grounded in a fact).
G3 then turns that sound graph into the agent's working memory. Together they are the DAG +
precondition that the ablation credits with *solvability* — without building any of the
expensive retrieval machinery.

---

## 4. Tier 2 / Tier 3 — defer, and why

### G4 (Tier 2, efficiency) — offline intent graph + 5-stage retrieval + bridge scoring
The offline MITRE-ATT&CK intent graph `G_o`, the merged graph, Algorithm 2's five stages
(`Qwen3-Embedding-4B` cosine Top-k → subgraph isomorphism → Jaccard fallback → goal
alignment → LLM Stage-5), and Algorithm 3's scoring. The ablation says this is **efficiency,
not capability** (§0). It is also the largest build and carries a **corpus-provenance risk**:
Intentest's `G_o` is distilled from Pentest-R1 data + public writeups with an explicit
leakage blacklist (PAGE 8-9). ARES would need its own clean-room, leakage-controlled corpus.
**Recommendation: benchmark the Tier-1 core first; only then weigh G4, and treat the corpus
as its own ADR.**

### G5 (Tier 3, robustness) — scheduler, leases, load balancing, degradation recovery
Algorithm 1, the 4-state claim/lease FSM, the six-step load balancer, two-phase degradation
recovery, container isolation (PAGE 5-7). These are **multi-worker** concerns; ARES v1 is a
single loop. Defer until/unless ARES goes concurrent. Two portable crumbs regardless of
concurrency:
- **Salvage partial facts on exhaustion.** Intentest's degradation phase flushes residual
  `stdout/stderr` into facts before tearing down (PAGE 6). ARES already keeps a partial
  trajectory on `MaxTurnsExceeded` (`sdk_engine.py:401`); extend that to flush facts to the
  graph so a budget-exhausted run still leaves durable state.
- **The 4-state intent FSM** only earns its keep once there is concurrency; our richer FSM is
  fine for single-worker v1.

---

## 5. What to deliberately NOT adopt (keep ARES's stronger choices)

- **Keep the finding/verdict tier + confirmer.** Intentest has no separate finding concept —
  hitting the goal is just `COMPLETED`. ARES's `finding` + `confirm()` + verdict taxonomy
  (rule #2) is strictly stronger evidence discipline. Map Intentest's "verified fact that
  hits the goal" onto an ARES *confirmed finding* where the outcome is a vulnerability; keep
  `record_finding` as the only path to `confirmed` (`store.py:354`).
- **Keep structural scope at the tool layer.** Intentest's container isolation + precondition
  are complementary to, not a replacement for, the `GuardedRunner`. ARES keeps scope
  enforcement where it is (rule #1); the precondition (G2) is an *additional* guard on
  *intent*, not a substitute for scope on *actions*.
- **Keep `inferred` facts as a concept** (just exclude them from *authorising* intents, G2).

---

## 6. Open questions to settle in the ADR / benchmark

1. Does an `inferred` fact satisfy the G2 precondition? (Recommendation: no — require
   `observed`/`origin`/confirmed-finding.)
2. G2 enforced at creation (a) or at authorization (b)?
3. Back-edge name and exact semantics (`produces` vs `observes`); one back edge per fact, or
   allow several intents to co-produce a fact?
4. G3 context: digest-only vs. digest + bounded transcript tail; size cap; refresh cadence.
5. Is G4's five-stage retrieval worth the build for ARES's web SSRF/IDOR scope, or does a
   lighter heuristic capture most of the efficiency gain? **Benchmark Tier-1 first.**
6. How do we *measure* the DAG's benefit on ARES-like tasks rather than trusting the paper's
   CTF numbers? (Tie into [`docs/research/red-agent-benchmarks.md`](research/red-agent-benchmarks.md)
   — candidate oracle-based web benchmarks: CVE-Bench, crAPI.)

---

## 7. Proposed sequencing (recommendation only)

1. **ADR** proposing the Tier-1 core (G1 back edge, G2 precondition, G3 graph-in-the-loop +
   digest), with alternatives (G2 a/b; digest-only vs hybrid) and a benchmark plan. Per
   rule 3 this needs the team's ratification — not mine.
2. On ratification, an OpenSpec change for G1+G2 (pure graph-core, small, well-tested), then
   a second for G3 (the loop integration).
3. Benchmark the Tier-1 core on an oracle-based web task before deciding anything about G4.
4. Revisit G4/G5 only with those numbers in hand.

Nothing above is built or decided. The next step that needs a human is the ADR and its
ratification; the next step I can do on request is draft that ADR (alternatives + benchmark
design) or prototype G1+G2 behind the existing guards.
