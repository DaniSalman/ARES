# ARTEX reference selection for ARES v2: jiwoochris/artex-global vs BaaRai/ARTEX

> **Authorization + scope.** This is read-only source research. No ARTEX code was built or run,
> and nothing touched a target. Both repositories were bare-cloned into a session scratchpad
> outside the ARES tree and read with `git show`/`git archive`. ARTEX is AGPL-3.0 and ARES is
> MIT, so this note describes behavior in our own words and cites file paths and line numbers as
> provenance. No upstream code or prompt text is reproduced.

**Roadmap milestone:** M1, task **T1.2: source selection**
([roadmap](../roadmaps/ares-v2-planner-memory-roadmap.md)).
**Date:** 2026-12-02.
**Status:** comparison complete for the six requested areas. **The human selection is still
pending.** The recommendation below is a lean, not a decision.

## 0. Provenance labels (used in every ARES v2 document from session 3)

| Label | Meaning | What it does **not** establish |
|---|---|---|
| **[BaaRai@pin]** | Read in `BaaRai/ARTEX` at `e38f58d46ef25c8a1929e9ff4809b9fad793e139`, the recommended reference (selection pending). | That the behavior originated with BaaRai, or existed before the fork. |
| **[both-pins]** | Identical in both pinned repositories **and** present in their common ancestor tree (BaaRai `2bd1dab` = jiwoo `d0033724`, 2026-10-03). | **That it is original upstream behavior.** The commits carry Autumn-27 author metadata, but `Autumn-27/ARTEX` is unavailable (404), the histories were rewritten, and nothing was compared against an upstream release. It shows only that the behavior predates the split. |
| **[BaaRai-only]** | Added or changed in BaaRai after the fork point. | That it is on by default. Each row states the default separately. |
| **[jiwoo-only]** | Added or changed in jiwoo after the fork point. | — |
| **[catalog-claim]** | Prose in the earlier ARES research, not checked against source. | Anything about the source. |
| **[ARES-adaptation]** | A deliberate ARES deviation with a recorded reason. | Parity. |
| **[pending]** | Not yet located or read. | — |

The words "upstream" and "original ARTEX" are not used unqualified as provenance. The binding
reference for v2 parity is **[BaaRai@pin]**. **[both-pins]** is supporting history only.

## 1. Pins

| Item | Value |
|---|---|
| `jiwoochris/artex-global` HEAD | `06b36d7219244c5e2b6467394f60eca160c785cf` (2026-11-20, tag line `v0.3.15-global.1`), AGPL-3.0, not a GitHub fork, 801 commits |
| `BaaRai/ARTEX` HEAD | `e38f58d46ef25c8a1929e9ff4809b9fad793e139` (2026-12-02, after tag `v0.7.1`), AGPL-3.0, not a GitHub fork, 1855 commits, pushed the day of this review |
| Shared root commit | `0ef8561411dd1757e41ba3c45d1436e1fd3774f1` (both) |
| **Common-ancestor fork point** ([both-pins]) | the merge of PR #189, Autumn-27 author metadata, 2026-10-03: `d0033724a63aefbbcc1ed022b0faf4dc4a1fce51` in jiwoo = `2bd1dab7c74f33bf32080376837d25a27e5cb8ec` in BaaRai. **The trees are byte-identical** (`rev-parse ^{tree}` equal). |
| Session-compaction SDK (separate repo, Apache-2.0) | jiwoo: `github.com/Autumn-27/norma v0.4.4`. BaaRai: `go.mod` names `v0.4.11` but `replace`s it with `github.com/BaaRai/Norma v0.4.13`. The fork point used `v0.4.3`. **Not yet read** (task T1.2b). |
| `Autumn-27/ARTEX` (the catalog's upstream) | **HTTP 404**, no longer available. Its history survives in both repositories above. |
| `RuoJi6/ARTEX` | Exists, but was outside this request. Not compared. |

**How the histories relate.** Only 13 commits match by SHA. Matching by (author, author date,
subject) instead finds **451** identical commits. At least one of the two histories was
rewritten, so the hashes differ even where the content is the same. Both repositories share a
history with Autumn-27 author metadata up to 2026-10-03, and their trees are identical at that
point. That tree is **[both-pins]**. It has not been confirmed as the original upstream
publication, because `Autumn-27/ARTEX` is unavailable. After that:

- **jiwoo** stayed on the common-ancestor code (version label v0.3.15). It localized it
  (Korean, English, Spanish, Japanese), rebranded it, and added documentation, auth/intercept
  hardening, a tool-name alias layer and a `norma` bump to 0.4.4 (its subject: a Gemini
  `thought_signature` multi-turn 400 fix).
- **BaaRai** continued development through releases v0.4.0 (2026-10-23) to v0.7.1 (2026-12-01).
  Its 1842 post-split commits are mostly BaaRai's own, plus about 338 Autumn-27 commits and
  external contributors.

## 2. [both-pins] vs fork-specific, by area

The "[both-pins] fork point" column was read in the common ancestor tree (file:line in that
tree). It shows the behavior predates the split, **not** that it is verified original upstream
behavior (see §0). Session 3 re-verified the memory rows (§2.3, §2.5) at **[BaaRai@pin]**, and
the authorization model is in §2.7. A delta is listed
only where the fork changed behavior. **jiwoo's edits to the planner and worker in these files
only append a language directive to prompts and translate prompt and log strings.** For example,
`agent/planner.go` changes one line, `agent/worker.go` two, and the `server/engine_timeout.go`
diff is log text plus a translated round summary. `agent/coldgraph.go`, `agent/compaction.go`,
`agent/noa.go`, `agent/tools_digest.go`, `db/digest.go` and `db/exploration.go` are
**unchanged** in jiwoo.

### 2.1 Planner scheduling

| Behavior | [both-pins] fork point | jiwoo | BaaRai (HEAD `e38f58d`) |
|---|---|---|---|
| Wake debounce | 800 ms coalescing window (`server/engine.go:390`, loop at `:808-816`) | same | same value (`server/engine.go:546`). The loop gains a context-cancel exit. |
| Heartbeat | per-task `PlanHeartbeatSeconds`, **default = floor = 600 s** (`db/tasks.go:83`, `server/engine.go:781-805`) | same | same floor (`db/tasks.go:96`). Adds stale-heartbeat recovery (`server/engine.go:1236-1254`). |
| Intents per round | "at most 4" is a **prompt rule, not code-enforced** (`agent/planner.go:335`) | same (translated) | same rule (`agent/planner.go:519`), plus a seed-intent cap and budget (`agent/taskclock.go:71`, 180 s) |
| Empty/stall rounds | (not yet traced) | same | adds planner progress tracking, retry backoff and empty-round recovery (#676, `agent/planner_progress.go`, migration `0021_planner_progress.sql`), plus quiet mode (opt-in), focus, and hypothesis and capability ledgers |
| Bootstrap read-only probe | **not located yet** | — | — |

### 2.2 Worker lifecycle

| Behavior | [both-pins] fork point | jiwoo | BaaRai |
|---|---|---|---|
| Claim | conditional `UPDATE … SET state='running' WHERE … state='open'` and success iff one row changed (`db/exploration.go:1173-1181`) | same | adds a **random claim token, lease heartbeat every 15 s and a 90 s TTL** (`db/exploration.go:34,38,1403-1421`). Claims also require `not_before` readiness, a time-delay retry backoff and not a dependency (`db/intent_schedule.go:40`). |
| Terminal mapping | error → `blocked`. Harness `MaxTurns` or `Timeout` → `exhausted`. Planner kill → `stopped` (no write-back). Task already done → `stopped`. Exhausted LLM quota → blocked reason. Then the planner is notified with the intent id (`server/engine.go` ≈`:1110-1160`). | same | restructured. Adds an `operator_handoff` cause, NOA-budget refusals not rerun, provider refusals reported rather than rerun as idle turns (per commit subjects). **Not yet traced line by line.** |
| Paused → running | — | same | `ClaimPausedIntentToken` (human-message path, `db/exploration.go:1423`) |
| Thinking-only nudge | default **2** per run (`server/engine.go:552`, check at `:610`) | same | same default (`server/engine.go:709`) |

### 2.3 Graph context (planner overview)

| Behavior | [both-pins] fork point | jiwoo | BaaRai |
|---|---|---|---|
| Overview caps | open intents 30 (by priority), recent done 12, findings 10, **recent facts 20, newest first, excluding hidden members**, digests 15 (`agent/tools.go:411-503`) | same | same caps (`agent/tools.go:586-721`). Adds stagnation detection (`:49`), fact-evidence bounds (`:1992-1995`), and untrusted-data framing of agent-derived fields. |
| Older supporting facts | appear only as **parent ids** on intents (`compactIntents(…, parentsOf, yieldsOf)`, `:413`) plus `node_detail` / `list_facts` paging (`:937-958`) | same | same mechanism (`agent/tools.go:588,602,717`), plus `agent/intent_context.go` and `db/intent_context.go` (not yet read) |
| Paused intents block | (not in the overview) | same | **[BaaRai-only]** `paused_intents` with lineage (`agent/tools.go:610`) |

### 2.4 Session compaction (the live conversation)

| Behavior | [both-pins] fork point | jiwoo | BaaRai |
|---|---|---|---|
| Mechanism | **not ARTEX code.** Each agent passes `compaction.Config{ContextWindow}` to the `norma` SDK harness (`agent/provider.go:131-136`, used at `agent/planner.go:431`, `agent/chat.go:152`, `agent/mainagent.go:160`). The real compaction algorithm lives in `norma`. | `norma v0.4.4` | `BaaRai/Norma v0.4.13`. Adds `agent/session.go`, `db/llm_context.go`, `server/llm_context.go` and transcript-restore failure handling (#773fa91). |
| noa | `norma/noaadapter`, **opt-in** per agent, **mutually exclusive** with built-in compaction; on failure it falls back to built-in (`agent/noa.go:17-28,46-47`) | same | adds a NOA budget sized to the window, refusing irreducible requests (`agent/noa_budget.go`) |

### 2.5 Cold-graph summaries and revival ([both-pins]; unchanged in [BaaRai@pin])

| Behavior | [both-pins] fork point, **re-verified at [BaaRai@pin] in session 3** | jiwoo | BaaRai |
|---|---|---|---|
| Hot set | Walk **toward ancestors along every non-`covers` edge** from each live intent; live = `open`, `running` or `paused`. Live intents' **direct children** are also hot (`agent/coldgraph.go:66,84-93,105-133`). | same | same (comment translated only) |
| Foldable kinds | **only `intent` and `fact`**. Finding, goal, hint, begin and digest are never folded (`agent/coldgraph.go:97`). State is not filtered beyond hotness, so a cold `origin` or `dismissed` fact is foldable. | same | same |
| Eligibility delay | continuously cold for **R = 6** planner rounds, tracked as a per-node `cold_since_round` stamp that resets on reheating (`agent/coldgraph.go:41,45,161-190`) | same | same |
| Grouping | connectivity, then same-parent **singleton rescue**. Blocks smaller than **K = 2** are skipped. Parents are anchors, not members (`agent/coldgraph.go:42,194-240`). | same | same |
| Triggers | **minor** when ≥ **20** uncovered cold nodes; **major** when ≥ **8** active digests. Background goroutine, **60 s** cooldown, **5 min** cap. Runs on each planner round (`agent/compaction.go:39,50-100`, called from `agent/planner.go:358-360`). | same | same thresholds. Adds provenance attributes to the compression input, untrusted-data rules in the summarizer prompt, and a retry on a provider "thinking between tools" error (#550). |
| Reuse | major re-derives all groups and **reuses any digest whose member signature (members + content versions) is unchanged**; stale ones are superseded (`agent/compaction.go:195-250`) | same | same |
| Membership | digest node + `covers` edges; `covers` is excluded from causality (`db/digest.go:122-200`) | same | same |
| Revival | **Per member:** a covered member is hidden only while it is still cold. A member that turns hot is shown individually again (`agent/tools_digest.go:86-101`, `agent/tools.go:406-410`). Active digests are still listed, newest-member first, capped at 15 (`agent/tools_digest.go:45-80`). | same | same |

**[BaaRai@pin] line references (session 3):**

- `agent/coldgraph.go:45` (R=6, K=2), `:66` (`covers` skipped), `:84` (live intent), `:97`
  (foldable kinds).
- `agent/compaction.go:55-58` (N=20, M=8, 60 s, 5 min), `:85` (background).
- `agent/tools_digest.go:45,89,98` (digest listing; per-member hidden predicate). The BaaRai
  diff of this file only translates text.
- `agent/tools.go:581-585` (render-time hot set and hidden predicate), `:679` (recent facts 20).

### 2.6 Budget handling

| Behavior | [both-pins] fork point | jiwoo | BaaRai |
|---|---|---|---|
| Per intent | `MaxTurns` (**0 = unlimited** by default, configurable per agent) plus a wall-clock run timeout. The SDK harness owns the budget and the settlement wrap-up turn (`agent/worker.go:65,144-157,455,527-528`). | same (wrap-up prompt translated) | adds **hierarchical turn/token budgets** (task → intent → planner round), **off by default**, via `ARTEX_TASK_BUDGET_*` / `ARTEX_INTENT_BUDGET_*` (`agent/budget.go` header, `server/engine_budget.go`), plus a planner budget countdown, `POST /extend`, and enforced planner run budgets (#705) |
| Task deadline | settlement: the final planner round judges goals and in-flight runs drain, then a hard cancel after a grace period (`server/engine_timeout.go:187-266`) | same (log text) | 186 changed lines (diff stat), and revive clears the settle state (per commit subjects). Not yet traced. |

### 2.7 Authorization on the planner and worker (session 3)

| Mechanism | [both-pins] fork point | [BaaRai@pin] |
|---|---|---|
| Prompt framing | (not traced at the fork point) | The planner and worker system templates both frame the work as an *authorized* penetration test. The worker is told to operate only within the authorized scope, and attached "operation constraints" at the top of the system prompt take highest priority (`agent/worker.go:276-281`, `agent/planner.go:472-477`). |
| Per-call hook | Every tool call passes a `PreToolUse` hook (`guard/guard.go` header) | Same, wired **per role**. The planner session gets the target guard's hooks plus budget and spill hooks (`agent/planner.go:705-708`, `server/engine.go:1188`). The worker gets the guard's hooks wrapped in steering hooks (`server/engine.go:1459-1460`, `agent/worker.go:731-733`). Both run under a task target scope in their context (`server/engine.go:1046,1436`). |
| RoE scope mechanism | **Removed.** The guard header says the RoE authorization-scope mechanism "was removed; a replacement may be added later". Destructive and exfiltration gating lives in DB intercept rules seeded as built-ins that **users can disable or delete**. | Same header (`guard/guard.go:1-7`). |
| Target gate | absent | **[BaaRai-only]** For each call the gate extracts the network targets, applies asset block rules and exemptions, resolves the addresses and looks up pins (`intercept/target_gate.go:80-150`). A target not covered by a pin becomes an **approval request: one human click per host creates a pin**. The gate defaults **on for scoped tasks** and can be turned off (`server/server.go:1856`), in which case "nothing is extracted". Every redirect hop is re-checked, and dialing is pinned. |

**What this means for ARES (not a decision).** In ARTEX, authorization is per-role hooks plus a
human-approvable target gate. The allowlist is not compiled in: a human click at run time can
admit a new host, and the built-in destructive rules can be disabled. ARES's non-negotiable rule
1 (CLAUDE.md, AGENTS.md, RoE §6–§7) requires a compiled allowlist checked before any I/O, with
scope changes only by a reviewed PR. So **faithful adoption is possible only where ARTEX adds a
check**:

- per-role hooks on every planner and worker call;
- scope context on both sessions;
- authorization text in both prompts;
- redirect-hop re-checks.

The run-time approval path that would widen scope, and the disable-able rules, conflict with
ARES rules that cannot be waived in a session. This needs to be raised with the human (roadmap
§5B).

## 3. Corrections to existing ARES research

The [catalog](artex-idea-catalog.md) and [QA audit](artex-qa-audit.md) were written from the
jiwoo fork without a recorded SHA. Read at the common-ancestor fork point (**[both-pins]**),
and for the memory items also at **[BaaRai@pin]**:

1. **Revival.** The catalog says a digest appears in the snapshot only while *all* its members
   are cold. The verified rule is **per member**: a revived member reappears individually, and
   the digest stays listed.
2. **Hot-set edges.** Traversal follows **every** non-`covers` relation toward ancestors, not only
   `derived_from`/`yields`. In ARES terms that means `derived_from`, `produces`, `yields`,
   `proves` and `spawns`.
3. **Foldable kinds.** These are intent and fact in any state, which includes origin and
   dismissed facts once they are cold. The catalog's "fact or settled intent" is consistent
   only because live intents are always hot.
4. **"≤ 4 intents per round" is a prompt instruction**, not a code-enforced cap.
5. **Session compaction is the `norma` SDK's built-in mechanism**, configured by the context
   window. It is not ARTEX code. Parity therefore requires pinning and reading `norma` as well.
6. **The overview's fact list is a recency window** (the newest 20 unfolded facts). Older
   supporting facts are reachable through intent parent ids and retrieval tools, not inline.
7. These defaults are now read in source: R=6, K=2, N=20, M=8, compaction cooldown 60 s and
   max 5 min, heartbeat 600 s (default and floor), debounce 800 ms, nudge cap 2. All are
   **[both-pins]**; the memory ones are also re-read at **[BaaRai@pin]**. None is verified as
   original upstream behavior.

## 4. Recommendation (lean, not decided)

**Lean: `BaaRai/ARTEX` at `e38f58d46ef25c8a1929e9ff4809b9fad793e139` as the single primary
reference.** *(Kept as the recommendation in session 3, pending the human's selection.)* Every
parity row cites **[BaaRai@pin]** and also states whether it is **[both-pins]** or
**[BaaRai-only]**. Each BaaRai-only behavior is adopted only by explicit human choice, with its
default (on or off) recorded.

- **For memory, the choice changes nothing.** Hot/cold, grouping, triggers, reuse, membership
  and revival are the same algorithm in both repositories.
- **jiwoo adds nothing behavioral in the six areas.** Its deltas are localization, docs and
  security hardening outside the planner and memory core. Choosing BaaRai therefore does not mix
  forks.
- **BaaRai is the active continuation.** It adds behavior v2 may want in the runtime: claim
  leases with fencing tokens, empty-round recovery with backoff, and hierarchical budgets (off
  by default). Some of it is off by default and must stay labeled as such.
- **Risk.** BaaRai moves fast (pushed on the day of this review). Pin the SHA and do not track
  `main`. If later review finds a BaaRai-only change is unsuitable, the [both-pins] behavior at
  `2bd1dab` remains a coherent fallback within the same history, because it is an ancestor of
  the selected SHA.
- **Alternative:** jiwoo at `06b36d7`, which is the common-ancestor code (version label
  v0.3.15) plus localization.
  It is simpler and frozen, but lacks the claim leases and progress recovery, and uses an older
  `norma`.

**For a human to decide:** the primary repository and SHA. Also confirm the matching Norma pin
(`BaaRai/Norma v0.4.13` if BaaRai is chosen).

## 5. Still open (does not block the selection decision)

- **T1.2b:** pin and read Norma at the selected version for the session-compaction mechanism
  (M01): thresholds, summarization, tool-pair handling and reasoning metadata.
- Not yet located or traced: the bootstrap read-only probe rule, the stall policy at the fork
  point, BaaRai's terminal-cause restructuring, and `intent_context.go`.
- RuoJi6/ARTEX was not compared (outside this request).
