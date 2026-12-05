# ARTEX → ARES v2 planner/memory: behavior-parity inventory (pre-source)

> **Authorization + scope.** This is a read-only research note. It authorizes no target
> activity. Any ARES run stays limited to the allowlist in
> [RULES_OF_ENGAGEMENT.md](../RULES_OF_ENGAGEMENT.md), enforced in code. ARTEX source, when it
> is pinned, is read for verification only and is never run against a target.

**Roadmap task:** T1.1 in [the v2 roadmap](../roadmaps/ares-v2-planner-memory-roadmap.md).
**Written:** 2 December 2026. **All ARES file:line references are at commit `5957b77`.** The
parallel ADR-0020 session is editing `sdk_engine.py`, `http_tool.py`, `confirm.py` and
`findings.py` in the working tree, so the line numbers will move when that work lands. Re-check
them against the merged revision before quoting them in a spec.
**Status:** inventory complete for the ARES side; **the ARTEX side is not source-verified.**

## 0. Read this first: what this document does and does not establish

> **Update (session 2, 2026-12-02).** The candidate sources are now pinned and compared in
> [artex-reference-selection.md](artex-reference-selection.md):
> `BaaRai/ARTEX@e38f58d4…` and `jiwoochris/artex-global@06b36d72…`, with a byte-identical
> common-ancestor fork point (`2bd1dab` / `d0033724`; label **[both-pins]**, which is *not* verified
> original upstream; see the selection record §0). Many catalog defaults are now
> **read in source** ([both-pins]; the memory items are re-read at [BaaRai@pin] in session 3):
>
> - R02: heartbeat 600 s.
> - R03: debounce 800 ms.
> - R07: "≤4" is a prompt rule only.
> - R14: the claim is a conditional update.
> - R15: terminal mapping.
> - R19: nudge cap 2.
> - M02–M09: hot set over every non-`covers` edge, foldable = intent and fact, R=6, K=2,
>   N=20, M=8, signature reuse, **per-member revival**.
>
> Three catalog claims were **corrected** (see the selection record §3): revival, hot-set
> edges, and session compaction living in the Norma SDK. Rows below are not yet rewritten.
> That happens in T1.3–T1.5 **at the human-selected reference**, so until then use the
> selection record for verified values. Session 1's text below is kept as written.

**There was no pinned ARTEX source in session 1.** This session searched the repository and the local disk
(`C:\Users\Admin`, six levels deep) and found no ARTEX checkout and no recorded commit SHA. The
catalog cites `jiwoochris/artex-global`, a fork of `Autumn-27/ARTEX`. The earlier
[QA audit](artex-qa-audit.md) read `db/schema.sql`, `db/exploration.go` and `db/assets.go` from a
clone of that fork but recorded no SHA. The unmerged
[engine evaluation note](https://github.com/DaniSalman/ARES/blob/eval/task/digest-delivery-ab/docs/research/ares-engine-and-addon-evaluation.md)
(branch `eval/task/digest-delivery-ab`) adds a third candidate, `RuoJi6/ARTEX`, and says the
fork and that continuation have distinct provenance.

So each row below carries one of these labels:

| Label | Meaning |
|---|---|
| **ARES ✔** | Checked in this session against the current ARES code, with a file:line reference. |
| **ARTEX-audit** | Read from ARTEX source by the earlier QA audit. The revision is unknown, so the row must be re-checked at the pinned SHA. |
| **ARTEX-claim** | Taken only from the catalog's prose or pseudocode. **This is a hypothesis.** It is not a parity claim. |
| **Pending** | Needs the pinned source. The upstream reference is the path to check first. The real implementation may sit elsewhere. |

Every number from the catalog (heartbeat 10 min, ≤4 intents per round, ≤3 bootstrap calls,
R=6, K=2, N=20, M=8, nudge cap 2) is an **ARTEX-claim** until it is read at the pinned SHA.

**Licence.** ARTEX is described as AGPL-3.0, and ARES is MIT. Rows describe behavior in our own
words. When ARES adopts a verified behavior, it is reimplemented clean-room in Python. No
upstream code or prompt text is copied. File paths are cited as provenance only.

## 1. What is needed to finish this inventory (T1.2–T1.5)

1. **A human chooses the reference repository.** The options are `jiwoochris/artex-global` (the
   one the catalog cites), `Autumn-27/ARTEX` (its upstream) or `RuoJi6/ARTEX` (the maintainer
   continuation). The human also authorizes a read-only clone, kept outside the ARES tree (for
   example `../artex-src`) and never added to the ARES repository. This session started no
   download because the roadmap requires authorization first.
2. **Record the pin:** repository URL, the full 40-character commit SHA, the commit date, the
   licence file and the default branch.
3. **Fill the pending fields at that SHA:** the actual file:line, trigger, inputs and outputs,
   state change, failure behavior and the real default values. Follow call paths beyond the
   files named in the catalog.
4. **Mark each row:** *verified identical*, *verified with an ARES adaptation (reason)* or
   *upstream differs from the catalog (correction)*.

## 2. Semantic mapping: ARTEX exploration graph ↔ ARES Intentest-derived DAG

ARTEX's exploration graph is related to Intentest's fact-intent DAG but is not the same system.
ARES keeps the Intentest-derived relation **verified fact(s) → intent → newly observed fact(s)**.
"Back edge" in ARES means the belief-update edge (`produces`, intent → new fact). It does **not**
mean an edge that closes a cycle. `Store.add_edge` rejects every cycle
([store.py:586-592](../../src/ares/red/graph/store.py)).

| Concept | ARTEX (label) | ARES today (ARES ✔) | Mapping note / open point |
|---|---|---|---|
| Node kinds | begin, goal, intent, fact, finding, hint, **digest** (ARTEX-claim §1.2/§7) | begin, goal, intent, fact, finding, hint. **No digest/summary kind** ([types.py:42-50](../../src/ares/red/graph/types.py)) | v2 must add a summary node kind. **Naming collision:** ARES already uses "digest" for the Intentest-style context text built by [digest.py](../../src/ares/red/graph/digest.py). Lean, not decided: call the new kind `summary`. |
| origin fact → goal | `spawns` (ARTEX-claim) | `SPAWNS` exists. The SDK path creates no `spawns` edge; the goal and origin are separate nodes ([sdk_engine.py:655-671](../../src/ares/red/sdk_engine.py)) | v2 should write the edge if the pinned source does. |
| evidence → intent (justification) | `derived_from`, parents only fact/finding (ARTEX-claim §1.3, `add_intent` `parent_ids`) | `DERIVED_FROM`, parents fact/finding enforced ([lineage.py:43-47](../../src/ares/red/graph/lineage.py)) | Same direction and restriction. This is Intentest's *front edge*. |
| intent → produced fact | `yields` (intent → fact **or** finding) (ARTEX-claim §1.2) | `PRODUCES` intent → fact (Intentest back edge), written atomically with the fact ([store.py:408-450](../../src/ares/red/graph/store.py)). `YIELDS` is used only intent → finding ([sdk_engine.py:453](../../src/ares/red/sdk_engine.py)) | **ARES splits ARTEX's `yields`:** ARTEX `yields`(→fact) maps to ARES `produces`, and ARTEX `yields`(→finding) maps to ARES `yields`. The hot-set traversal (M02) must follow **both** ARES relations wherever ARTEX follows `yields`. |
| fact/finding → goal | `proves` (ARTEX-claim) | `PROVES` exists but is unused in the SDK path | v2 goal evaluation would write it. Only evidence-backed goals, never a planner declaration. |
| summary → member | `covers` (ARTEX-claim §7) | **absent** | Add `covers`. A summary is a *representation* of evidence and never grounds an intent (D06). |
| Fact lifecycle vs confidence | state {confirmed, dismissed, origin}, confidence in payload (ARTEX-audit) | state {active, dismissed, origin}, separate confidence column ([states.py:55-59](../../src/ares/red/graph/states.py)) | The rename to `active` is deliberate (no collision with the verdict taxonomy). |
| Intent lifecycle | open → running → {done, blocked, exhausted, stopped, deleted}, paused (ARTEX-claim/audit) | identical set, `paused → open` ([states.py:33-42](../../src/ares/red/graph/states.py)) | Is `running → paused` the only route to pause? Does a paused intent reopen with its transcript? Pending (R16). |
| Grounding precondition | not documented as a runtime gate. Only the `parent_ids` restriction is claimed. | an intent can enter `running` only with a verified parent: an observed or origin fact, or a confirmed finding. A dismissed or inferred-only parent does not count ([store.py:717-737](../../src/ares/red/graph/store.py), gate at [store.py:550](../../src/ares/red/graph/store.py)) | **An ARES-specific invariant (ADR-0015 G2), kept in v2.** If ARTEX has no such gate, this is a deliberate deviation. |
| Acyclicity / cross-run edges | dedup on (exploration, src, rel, dst) (ARTEX-audit). Acyclicity is not documented. | self-loop, cross-run and cycle rejection ([store.py:576-592](../../src/ares/red/graph/store.py)) | ARES keeps these invariants regardless of upstream. |
| Finding verdict | report_finding when the worker itself triggered the vulnerability; retester {reproduced, fixed, inconclusive} (ARTEX-claim §6) | only the independent confirmer produces `confirmed`; taxonomy {confirmed, needs_validation, rejected} | ARES does not adopt ARTEX's worker-asserted finding or its judge. The planner, worker and summarizer never promote a verdict. |

**How each exchange relates to an intent (lean, not decided).** In v1 every tool call becomes
its own intent, grounded on the *latest* observed fact
([sdk_engine.py:349-365](../../src/ares/red/sdk_engine.py), `authorize_probe`). That gives a
chronological chain, not a meaningful dependency. In v2, one intent is one coherent
investigation that the planner creates with explicit `parent_ids`. Each HTTP exchange or command
inside it becomes an **action record** keyed by (run, intent, sequence, exchange id), not a new
intent. Each observed result becomes a fact with a `produces` edge from that intent, anchored to
its asset. The worker never creates intents.

## 3. Runtime: planner / worker / engine

Columns: **Behavior** · **Upstream reference to verify** · **Trigger · I/O · state · failure**
(ARTEX-claim unless marked) · **ARES today (ARES ✔)** · **Proposed v2 (lean)** · **Acceptance test** ·
**Status / difference**.

| ID | Behavior | Upstream ref | Trigger · I/O · state · failure | ARES today | Proposed v2 | Acceptance test | Status |
|---|---|---|---|---|---|---|---|
| R01 | Planner is the only intent generator | `agent/planner.go`, `agent/tools.go` (role catalogs) | Only the planner's tool catalog holds `add_intent`. Workers lack it. | No planner. Every probe creates an intent inside the tool wrapper ([sdk_engine.py:515-559](../../src/ares/red/sdk_engine.py)). | The intent-creation tool is planner-only and the worker catalog has no such tool. The store also rejects an intent with no planner-round provenance. | A worker script that tries to create an intent fails, and the graph is unchanged. | Pending |
| R02 | Planner wake events + heartbeat | `agent/planner.go`, `server/engine.go` | wakes on worker-done, finding-reported, goal add/edit/delete or intent-cancelled, plus a heartbeat (claim: 10 min) | n/a | Typed `planner_event` records. Heartbeat value to come from the source. | Each event type wakes exactly one round. A heartbeat with no events still plans. | Pending (default unverified) |
| R03 | Debounce coalescing | `agent/planner.go` | a burst of N events becomes one round listing N triggers | n/a | Coalesce window from the source. Deterministic clock in tests. | Three completions within the window produce one round with three triggers. | Pending (window unknown) |
| R04 | Concrete trigger rendering | `agent/planner.go` | The prompt names the finished intent id, its outcome and its output, not "something changed". | n/a | The overview includes a triggers block built from event records. | The rendered overview contains the intent id and terminal reason for each trigger. | Pending |
| R05 | Precomputed graph overview in the prompt | `agent/tools.go` (`graph_overview`) | counts, goals, open/running/recent intents with lineage, facts, findings, hints, coverage | The capped digest: 12 facts, 8 intents, 6 hints, newest kept ([digest.py:22-24](../../src/ares/red/graph/digest.py)). Plus an 8-message tail ([sdk_engine.py:66](../../src/ares/red/sdk_engine.py)). | A new overview renderer (M6). The v1 digest stays unchanged for v1. | Snapshot tests on fixture graphs. An old fact that supports active work appears past the old caps. | Pending |
| R06 | Bootstrap read-only probe exception | `agent/planner.go` | only at task start with zero facts, ≤3 read-only calls (claim), only to word the first intent | The origin fact grounds the first probe ([sdk_engine.py:666-671](../../src/ares/red/sdk_engine.py)). | Pending the rule: are origin facts counted as "facts" for "zero facts"? Every call still passes the GuardedRunner. | A bootstrap with facts > 0 is refused. The call cap is enforced. Calls stay read-only. | **Pending. Do not guess.** |
| R07 | Bounded intent batch | `agent/tools.go` (`add_intent`) | ≤4 intents per round (claim). `parent_ids` only fact/finding. `asset_ids` when targeted. | n/a (the `derived_from` restriction exists) | Batch cap from the source. Each intent validated: same run, verified parents, not summary-only. | Five intents in one round: the fifth is refused with a reason. An inferred-only parent is refused. | Pending (cap unverified) |
| R08 | Stall floor | `agent/planner.go` | goal unmet + no open/running intent + zero intents emitted → the round is invalid | n/a | Match the upstream progress/stall policy, including what happens after repeated empty rounds. | A scripted planner that emits nothing in the stall state is re-prompted or stopped within the documented bound. | Pending (retry bound unknown) |
| R09 | Goal-less mode | `agent/planner.go` | All goals met or abandoned → no LLM call. The task is done when the frontier drains. | n/a | Same. | Zero model calls once goals close, and done when the frontier is empty. | Pending |
| R10 | Goal proving and task completion | `agent/tools.go` (`prove_goal`), `server/engine.go` | The planner marks goals met. Task done cancels running workers (`stopped`). | The goal node exists. `PROVES` is unused. | Goal met only with evidence-backed `proves` edges from verified facts or confirmed findings. The planner never sets a finding verdict. | An unsupported "goal met" is rejected. Completion stops workers and keeps their facts. | Pending + **ARES adaptation** |
| R11 | Persistent to-do store | `agent/tools.go`, TodoStore location unknown | ordered {content, status} keyed by exploration, injected each round. Only the first unsatisfied step is dispatched. | n/a | `todos` table keyed by run. | A two-step chain: step 2 is not dispatched before step 1's evidence exists. | Pending |
| R12 | Worker trace search / get | `agent/tools.go` | The planner reads any intent's full tool trace. | Trajectory JSONL per run only ([sdk_engine.py:713-728](../../src/ares/red/sdk_engine.py)) | Read-only `get_worker_trace` over redacted action records. | The trace for intent X returns only X's actions, redacted. | Pending |
| R13 | kill_work / steer_work | `agent/tools.go`, `agent/worker.go` | kill → `stopped`. Steer injects one message before the worker's next tool call. | n/a | In the parity scope if the human approves. Milestone 12. | Kill yields `stopped` with cause `planner_kill`. A steer arrives once. | Pending; scope Q |
| R14 | Atomic claim | `db/exploration.go` (claim query) | Conditional update open → running. Success iff exactly one row changed. | n/a (single loop) | SQLite conditional `UPDATE … WHERE state='open'` with a row-count check in one transaction (storage adaptation). | Two concurrent claimers: exactly one wins. | ARTEX-claim; pending |
| R15 | Terminal-state mapping + named cancel causes | `agent/worker.go`, `server/engine.go` | done / blocked (error or model failure) / exhausted (budget, partial written back) / stopped (killed or superseded). Cancel cause threaded through the context. | v1 maps refusal → blocked, exit 0 → done, else stopped ([sdk_engine.py:373-395](../../src/ares/red/sdk_engine.py)). No exhausted path. | Explicit cause enum. Model or transport failure → `blocked` (an infrastructure outcome, never a negative security fact). | One test per cause → the expected state. A failed model call creates no negative fact. | Pending |
| R16 | Pause → reopen with resumed transcript | `agent/worker.go`, transcript store location unknown | Task paused → intent back to open. A later claim resumes the stored conversation. | n/a | `worker_sessions` table. Resumption keeps tool-call pairing and reasoning metadata (M01). | Pause mid-intent, resume, and the transcript is intact and the next call is well-formed. | Pending |
| R17 | Worker writes results as found | `agent/worker.go`, `agent/tools.go` | `record_fact` / `insert_assets` / `report_finding` during execution | Recorder writes per call. Findings go via `emit_finding` → confirmer ([sdk_engine.py:562-595](../../src/ares/red/sdk_engine.py)). | Workers record facts with provenance (intent, exchange id, identity label, status, observed/inferred, anchors). Findings go through the ADR-0020 submission path. | Facts exist before intent termination. An exhausted intent keeps partial facts. | Pending + ADR-0020 dependency |
| R18 | Role-scoped tool catalogs | `agent/tools.go` (§4.1) | planner and worker catalogs differ, DB-overridable prose | one tool list ([sdk_engine.py:500](../../src/ares/red/sdk_engine.py)) | Static role catalogs. No DB override (deliberate simplification, recorded). | Planner catalog contains no target-facing tool beyond the verified bootstrap rule. | Pending |
| R19 | Reasoning-only turn nudge | `server/engine.go` (`isThinkingOnlyTurn`, Stop hook) | A turn with only reasoning gets one nudge. Total cap per intent (claim: 2). | none. The SDK treats it as a final output. | Same cap from the source. Applies to planner and worker. | Three thinking-only turns → two nudges, then a bounded terminal outcome. | Pending |
| R20 | Deadline settlement | `server/engine_timeout.go` | The deadline flips the task to settling. The planner stops creating intents and judges goals. Workers write back. Timeout → `exhausted`, not `blocked`. | `max_turns` → `MaxTurnsExceeded` swallowed, partial trajectory kept ([sdk_engine.py:696-703](../../src/ares/red/sdk_engine.py)) | Settlement mode with a deterministic clock. | Deadline mid-intent: facts are kept, the intent is `exhausted`, and the final round creates no new intents. | Pending |
| R21 | Re-audit negatives (one re-verification) | `agent/planner.go` prompt rules | A thin or inferred negative gets exactly one re-verification intent. | n/a | Encoded as a bounded rule (count per original intent), not prompt-only. | A second re-verification for the same negative is refused. | Pending |
| R22 | Worker budgets (turns/time) | `agent/worker.go`, `server/engine.go` | Defaults unknown. | `Objective.max_steps` default 40 ([engine.py:47](../../src/ares/red/engine.py)) | Per-intent and per-task budgets. All roles' model calls and tokens counted. | Budget hit → `exhausted` with partial evidence. The counters add up. | Pending |

## 4. Memory: overview, hot/cold, summaries, session compaction

| ID | Behavior | Upstream ref | Trigger · I/O · state · failure | ARES today | Proposed v2 | Acceptance test | Status |
|---|---|---|---|---|---|---|---|
| M01 | Session compaction (live conversation) | `agent/compaction.go`, plus whatever agent harness ARTEX uses (unknown) | The catalog says the harness summarizes or drops older turns near the window. **It says nothing ARTEX-specific, so the real mechanism is unknown.** | v1 replaces history with the digest + an 8-message tail. A leading orphan tool result is dropped ([sdk_engine.py:75-99](../../src/ares/red/sdk_engine.py)). The known DeepSeek 400 on this path is unresolved (HANDOFF §5a). | Reproduce the verified harness behavior in the custom loop. Preserve call/result pairs, the contract, active evidence and `reasoning_content`. Documented overflow policy. | Compaction keeps every tool call matched and keeps reasoning metadata. An overflow follows the policy and never silently drops active evidence. | **Pending: largest unknown** |
| M02 | Hot set | `agent/coldgraph.go` | Hot = open/running/paused intents, their direct children, and their ancestors via `derived_from`/`yields`. | n/a | Pure function over (nodes, edges). Traverse `derived_from` upward, and `produces` + `yields` where ARTEX uses `yields` (§2). | Branching fixture: an unrelated old branch is cold, the active ancestry is hot. A chronological chain is shown to keep everything hot (regression for the v1 shortcut). | Pending |
| M03 | Kinds excluded from folding | `agent/coldgraph.go` | Finding, goal and hint are never folded (claim). Origin and paused unknown. | n/a | From the source, including the origin, dismissed and terminal cases. | Fixture per kind and state. | Pending |
| M04 | Continuous-cold delay | `agent/coldgraph.go` | A node must stay cold for ≥R consecutive planner rounds (claim R=6). Reset on reheating. | n/a | Per-node cold-since-round stamp. | Cold for R-1 rounds → not eligible. Reheated at R-1 → counter resets. | Pending (R unverified) |
| M05 | Grouping | `agent/coldgraph.go` | Connectivity groups, same-parent singleton rescue, minimum size K (claim K=2) | n/a | Pure grouping function. | Fixtures for connected, singleton-rescue and below-K cases. | Pending |
| M06 | Minor/major triggers + signature reuse | `agent/coldgraph.go` | Minor: ≥N uncovered cold (claim 20). Major: ≥M active summaries (claim 8). An unchanged member signature reuses the body. | n/a | Same thresholds from the source. Membership signature = hash of sorted member ids + member content version. | An unchanged group triggers no second summarizer call. | Pending |
| M07 | Background scheduling | `agent/coldgraph.go`, `server/engine.go` | non-blocking pass | n/a | Asynchronous job. Failure leaves the facts untouched and retries later. | A summarizer exception → zero facts lost, and the overview falls back to the members. | Pending |
| M08 | Summary node + `covers` membership | `db/schema.sql`, `agent/coldgraph.go` | Summary node with `covers` edges to members | n/a (no kind, no edge) | `summary` kind + `covers` relation. Members stay retrievable. Summaries never ground intents. | `covers` targets are listable. An intent whose only parent is a summary is refused. | Pending |
| M09 | Render-time revival | `agent/tools.go` / `agent/coldgraph.go` | A summary is shown only while all members are cold. A revived member appears in full next round. | n/a | Recompute the hot set every round. Hide a summary with any hot member, per the verified rule. | A fact folded for >12 facts and >8 messages is revived by a new intent and shown with full evidence. | Pending |
| M10 | "noa" (experimental) | `agent/noa.go` | feature-flagged and mutually exclusive with built-in compaction. Init failure → built-in. | n/a | **Excluded from the default.** Optional and separately flagged only if a reviewed proposal includes it. | The default configuration never activates noa. | Pending; exclusion is a lean |
| M11 | Evidence/trace recovery tools | `agent/tools.go` | read-only lookup of nodes and traces | v1 has none; the digest is the only view | `get_fact`, `get_lineage`, `get_worker_trace`, read-only and redacted | A folded fact's original evidence is retrievable by id. No credential appears. | Pending |

## 5. Evidence and safety: ARES keeps its own mechanism

| ID | Behavior | Upstream ref | ARES today | Proposed v2 | Status |
|---|---|---|---|---|---|
| E01 | Recorded traffic and search (MITM proxy) | `agent/worker.go` (`proxyEnv`), traffic tools | typed `http_request` exchanges. A bounded evidence store is being built by ADR-0020 (`src/ares/red/evidence.py`, in progress in the parallel session). | Reuse ADR-0020's store and exchange references. **No proxy in this change.** Decide after ADR-0020 lands whether its store covers "search before re-probing". | Lean; depends on ADR-0020 |
| E02 | Worker-asserted finding | `agent/tools.go`, `agent/finding_workflow.go` | only the confirmer confirms | Unchanged. Submissions go through ADR-0020 preflight and ownership gates. | **Deliberate deviation** |
| E03 | Retest taxonomy | `agent/retester.go` | confirmed / needs_validation / rejected. An inconclusive control holds (ADR-0019). | Unchanged | Deliberate deviation |
| E04 | Intercept/approval gate | §8 | structural GuardedRunner + allowlist | Unchanged. The planner cannot widen scope or grant credentials. | Deliberate deviation |

## 6. Findings from this pass (ARES ✔)

1. **The v1 grounding is chronological.** `authorize_probe` attaches every new intent to
   `_last_fact_id`, the most recent observed fact
   ([sdk_engine.py:349-365](../../src/ares/red/sdk_engine.py)). Run through any hot-set
   algorithm, this makes the whole history one ancestor chain, so nothing would ever turn cold.
   v2 needs explicit parent selection. Old v1 graphs cannot be reused as hot/cold test fixtures
   for meaningful branches.
2. **One intent per tool call.** v1 creates an intent per command or request
   ([sdk_engine.py:515-559](../../src/ares/red/sdk_engine.py)). Under a planner, that would
   flood the planner's frontier. Hence the action-record proposal in §2.
3. **ARES splits ARTEX's `yields`** into `produces` (→fact) and `yields` (→finding). Graph
   algorithms ported by behavior must follow both (§2).
4. **ARES has no summary node or `covers` edge**, and the name "digest" is already taken by the
   v1 context renderer. The new kind needs a different name.
5. **The context caps are fixed.** The digest keeps the newest 12 verified facts, 8 open
   intents and 6 hints. The tail is 8 messages. An old fact that supports current work falls
   out by age. This is the regression the v2 memory tests target (H5).
6. **`reasoning_content` is threaded per call id** in the SDK adapter
   ([sdk_engine.py:166-169, 221-222](../../src/ares/red/sdk_engine.py)). The graph path's 400
   on DeepSeek is unresolved, and ADR-0020 explicitly does not claim to fix it. A custom v2 loop
   does **not** fix it automatically. The v2 compaction design must carry this metadata
   explicitly (M01).
7. **The store is single-writer by design.** `Store` notes that concurrent writers are out of
   scope for v1 and that access is serial with `check_same_thread=False`
   ([store.py:142-160](../../src/ares/red/graph/store.py)). A worker pool needs a reviewed
   SQLite concurrency design (WAL, a connection per worker, conditional-update claims) and a
   test proving atomic claims (R14).
8. **The governing ADRs are still proposed.** ADR-0015 (the DAG), ADR-0016 (the asset graph),
   ADR-0018 and ADR-0019 are all `proposed` in [DECISIONS.md](../DECISIONS.md). v2 builds on
   their invariants. Under DECISION_PROCESS.md, a PR that depends on them stays draft until they
   are accepted.
