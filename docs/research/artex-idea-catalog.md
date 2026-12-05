# ARTEX idea catalog — ideas worth clean-room reimplementing in ARES

> **Provenance note (2026-12-02).** This catalog was written from `jiwoochris/artex-global`
> without a recorded commit, and `Autumn-27/ARTEX` now returns 404. Sources are now pinned and
> compared in [artex-reference-selection.md](artex-reference-selection.md), and several claims
> here are corrected there (§3):
>
> - **revival is per member** (§7);
> - **the hot set follows every non-`covers` edge** (§7);
> - **session compaction is the Norma SDK's built-in mechanism** (§7);
> - **"≤4 intents per round" is a prompt rule** (§2).
>
> Treat the defaults below as historical until they are checked against the selected reference.

## What this is

[ARTEX](https://github.com/jiwoochris/artex-global) (a localized fork of
`Autumn-27/ARTEX`) is an open-source, ~101k-line Go + Next.js autonomous
pentest platform: a Postgres-backed knowledge graph, a planner/worker LLM
loop, a MITM recording proxy, and an intercept/approval gate, wrapped in a
web UI. It is AGPL-3.0 licensed.

**ARES is MIT and must stay MIT.** Everything below is therefore a
description of ARTEX's *logic and data model*, written in my own words or as
neutral pseudocode, for a clean-room Python reimplementation — not a code
port. No ARTEX source is reproduced beyond short (1–3 line) illustrative
fragments explicitly marked "ARTEX reference," and file-path citations (which
are facts, not expression) so we can trace provenance later. Where a prompt
string, SQL schema or tool description is summarized, the summary is the
idea, not the text.

Scope note on §8 (safety/intercept): ARES already has its own hard
scope-enforcement (`GuardedRunner`) and its own confirmer. ARTEX's
intercept/judge design is extracted **only as a taxonomy of ideas** — ARES
keeps its own enforcement mechanism and does not adopt ARTEX's LLM-judge
architecture wholesale.

---

## 1. The dual-graph knowledge model

### 1.1 Global Asset Graph

**What it is.** A single, task-independent table of typed asset nodes shared
across every task/company in the install.

**How it works.** One `assets` table (ARTEX: `db/schema.sql` lines ~40–113)
holds six asset *types* as rows of one wide table, discriminated by a `type`
check constraint: `root_domain`, `ip`, `subdomain`, `app`, `service`,
`endpoint`. Each type uses a different subset of columns (domain/ICP for
root_domain; ip/open_ports/bound_domains for ip; url/status_code/technologies
for an HTTP service; url/method/params for an endpoint). Every asset row
carries:
- `company_id` + `company_source` (`explicit` vs `scope`-derived) — assets
  are attributed to an owning company either because a user said so or
  because they matched a scope rule (see §1.3).
- `task_ids BIGINT[]` — a many-to-many back-reference: the SAME physical
  asset (say, an IP) can be touched by multiple tasks; the array accumulates
  which tasks have seen it, without duplicating the row.
- Natural per-type uniqueness via partial unique indexes (e.g. one row per
  `(domain)` for root_domain, one per `(url, method)` for an endpoint) — so
  re-discovering the same asset from two different intents is an idempotent
  upsert, not a duplicate insert.
- `extra JSONB` catch-all plus typed columns for everything else
  (technologies[], auth[] as an *append-only* array, params[] likewise).

**Why useful for ARES.** This is the single most load-bearing idea in the
whole codebase: a red-team agent re-discovers the same hosts/endpoints over
and over across different exploration branches and different tasks. Without
a canonical, upsertable, globally-shared asset table, every intent either
re-inserts duplicates or has no way to check "has anyone already found
this?" The `task_ids` array + partial unique indexes is the cleanest part:
it lets one asset be legitimately "owned" by many tasks without N copies.

**Reuse value:** High — this is foundational; almost everything else
(dedup, coverage, cross-task blackboard) depends on it existing first.

**ARES adaptation notes:** In Python/Postgres (or SQLite for a lighter
deployment) build one `assets` table with a `type` enum/CHECK, one row per
asset, partial unique indexes per type, and a `task_ids` array/join table.
Keep the "explicit vs scope-derived" company/target attribution distinction
if ARES ever manages multiple clients/targets; for a single-authorized-target
lab this collapses to "owner = ARES's own RulesOfEngagement scope," so it
can be simplified to a boolean "in scope" flag initially and the
company/scope machinery (§1.3) can be deferred.

**Rough effort:** M (schema + typed upsert functions per asset type).

### 1.2 The per-task Exploration Graph

**What it is.** A separate, per-task reasoning DAG of typed nodes: `begin`,
`goal`, `intent`, `fact`, `finding`, `hint`, `digest` (ARTEX:
`db/schema.sql` `exploration_nodes`/`exploration_edges`, `db/exploration.go`).

**How it works.**
- Every exploration belongs to one task (`explorations` table: id,
  description, goal text, status open/achieved/failed).
- `exploration_nodes` holds all reasoning nodes with a `kind` discriminator
  and a `state` machine *scoped to each kind*: `intent` states are
  `open → running → {done, blocked, exhausted, stopped, deleted}` (with
  `paused` as a resumable pause state); `goal` states are
  `open → {met, abandoned}`; `fact` states are `{confirmed, dismissed,
  origin}`; `finding` is `{confirmed, dismissed}`; `hint` is
  `{active, consumed}`.
- `exploration_edges` is a typed, directed adjacency list with a closed set
  of relations: `spawns` (origin fact → goal), `derived_from` (parent
  fact/finding/intent → child intent — the *lineage* edge), `yields`
  (intent → fact/finding it produced), `proves` (fact/finding → goal, when
  marking a goal met), `covers` (a digest node → the member nodes it folds —
  see §7).
- Every node can optionally be *anchored* to one or more Asset Graph nodes
  via a join table `exploration_anchors(node_id, asset_id)` — this is the
  single link between the two graphs (§1.3 below).

**Why useful for ARES.** This is the structured "memory" that lets a
planner avoid re-deriving conclusions every wake-up, lets a worker see
"what's already known" before acting, and lets the system answer "why did
we do X" by walking `derived_from`/`yields` edges. The clean separation of
*fact* (an observation, confirmed or inferred, can be negative — "port
closed") from *finding* (a confirmed, PoC-backed vulnerability) from
*intent* (an open direction, not yet executed) maps directly onto ARES's
"Confirmed requires an executed PoC" rule (CLAUDE.md rule #2) — ARTEX
enforces exactly that distinction structurally, not just in a prompt.

**Reuse value:** High — this is the concrete data model that operationalizes
ARES's rule #2 and gives the orchestrator something queryable instead of
free-text scrollback.

**ARES adaptation notes:** Build this as a Python dataclass/ORM model over
the same node/edge shape. Keep the per-kind state machine as an explicit
enum + transition-guard function (not just a loose string field) — ARTEX
enforces it with a Postgres CHECK constraint; in Python this should be a
small `State` validator so an invalid transition raises instead of silently
corrupting the graph. Lineage edges (`derived_from`/`yields`) should be
first-class from day one, since §2's planner/worker handoff depends on being
able to answer "what facts justify this intent" and "what did this intent
produce."

**Rough effort:** M.

### 1.3 Linking the two graphs: exploration_anchors + scope/attribution

**How it works.** `exploration_anchors` is a plain `(node_id, asset_id)`
join table (ARTEX: `db/schema.sql` ~276). Any exploration node (most
commonly an `intent`, so "this direction targets these specific assets", or
a `fact`/`finding`, so "this result pertains to this asset") can anchor to
0, 1, or many asset rows. The planner's `add_intent` tool requires an
`asset_ids` array whenever the direction is about specific targets, and
**separately** supports `parent_ids` restricted to only `fact`/`finding`
node kinds (never other intents/goals/hints) — so an intent's lineage is
always traceable to *evidence*, never to "a vibe." Company/target scope
(`company_scope` table: domain/IP/CIDR/ICP/keyword rules with a strict
"reject bare TLD, require realistic CIDR width" guard) is a parallel
mechanism that auto-attributes newly discovered assets to the right
authorized target without the agent manually tagging every asset.

**Why useful for ARES.** The anchor table is what lets "coverage" (§1.4,
below) and cross-task blackboard sharing (§3) work: you can ask "which
assets has this task actually touched" by walking anchors, independent of
the free-text summaries. The `parent_ids` restriction (intents can only
derive from fact/finding, never from other intents) is a good discipline:
it forces the planner to always be able to point at *why* it is pursuing a
direction.

**Reuse value:** High (anchors) / Medium (scope auto-attribution — valuable
if ARES ever manages more than one authorized target, otherwise the simpler
single-target allowlist already in `GuardedRunner` covers it).

**ARES adaptation notes:** Implement the anchor join table from the start.
Defer full company/scope-rule auto-attribution; ARES's RulesOfEngagement doc
is already the authorization source of truth, so this becomes "is this
asset within the documented target list" rather than a separate inference
layer — but keep the *validation guard* idea (reject bare TLDs / overly wide
CIDRs when an agent tries to register a new in-scope asset) since it is a
cheap, high-value correctness check.

**Rough effort:** S (anchors) / M (scope rules, if ever needed).

### 1.4 Coverage as a derived, not stored, metric

**How it works.** "Coverage" is computed on demand from the anchor table +
task scope, never stored: `tested / denominator` where `denominator` is the
count of in-scope assets and `tested` is the count that have at least one
fact anchored to them, broken down `by_type`. The planner is explicitly told
(prompt discipline, not code) that this is a rough floor/acceptance check,
*not* the exploration objective itself — "depth over coverage," don't shelve
a promising lead just to pad the percentage (ARTEX: `agent/tools.go` the
`graph_overview` coverage block, `agent/planner.go` planner prompt §4
decision rules).

**Why useful for ARES.** A concrete anti-pattern guard: without this
distinction, a planner optimizing "percent of assets touched" degenerates
into shallow breadth-first sweeping instead of pursuing a high-value lead to
depth. The idea worth keeping is the *prompt-level principle*
("coverage is a floor, not a goal; prefer depth on promising leads, but keep
2–3 structurally different routes alive rather than collapsing onto one too
early") more than the exact SQL.

**Reuse value:** Medium — useful planner heuristic, cheap to encode as a
rule in ARES's planner prompt once the anchor/asset model exists.

**ARES adaptation notes:** Implement as a read-only query over the Python
models from §1.1/§1.3; surface it to the planner as one line in its
situational snapshot, not as a goal to optimize.

**Rough effort:** S.

---

## 2. Planner/executor coordination — the event-driven loop

**What it is.** The architectural heart of ARTEX: a single always-on
**planner** that is the *only* intent generator, and a pool of **workers**
that each execute exactly one intent to completion and stop (ARTEX:
`agent/planner.go`, `agent/worker.go`, `server/engine.go`).

**How it works (pseudocode, not ARTEX's Go):**

```
on task start:
    if no open/running intents exist: wake_planner()
    start N worker loops + 1 planner loop

planner_loop:
    loop:
        wait for: a debounce-coalesced burst of {worker-done, finding-reported,
                   goal added/edited/deleted, intent cancelled} events,
                   OR a heartbeat timer (default 10 min)
        if task is paused/deleting/terminal: skip this round
        if task has no open goals (goal-less / human-steered mode):
            do NOT call the LLM; just check "is the frontier drained" to decide done
            continue
        run one Plan() round:
            - render the concrete trigger(s) that fired this round (not a vague
              "something changed" — literally "intent #42 finished, output: ...",
              or "a finding was reported: ...")
            - inject a precomputed graph_overview snapshot (counts, goals, open/
              running/recently-done intents with lineage, facts, findings, hints,
              coverage) directly into the prompt, so round 1 of the LLM call
              already has full situational awareness without spending a tool call
            - planner may optionally do a tiny (≤3 calls) READ-ONLY probe ONLY at
              the very start of a task when there are zero facts yet, purely to
              word the first intent precisely — never to investigate or confirm
              anything itself
            - planner emits 0..N new intents (add_intent, batched in one call,
              ≤4 per round) and/or marks goals met (prove_goal) via tool calls
            - hard floor: if the goal is unmet AND there is no open/running
              intent at all, the planner MUST emit at least one intent this round
              (zero intents in that state = stalled task, not a valid result)
        if planner judged all goals met: mark task done, cancel any still-running
            workers (their output no longer matters)

worker_loop (one per pool slot):
    loop:
        if paused/deleting/terminal: sleep, retry
        intent = claim_next_open_intent()   # atomic CAS open->running
        if none: sleep, retry
        execute the ONE intent to completion:
            - write results back to the graph as they're found (facts via
              record_fact, assets via insert_assets, vulns via report_finding)
            - never generates new intents itself
            - on completion: SetIntentState(done | blocked | exhausted | stopped)
              depending on outcome (success / error / budget-exhausted / killed)
            - notify the planner (wakes it, with the finished intent's id attached
              as a concrete trigger for its next round)
```

Key design choices worth calling out individually:

- **Debounce, not instant replan.** A burst of N workers finishing at once
  coalesces into a single planning round with N triggers listed, instead of
  N separate LLM calls.
- **CAS claim, not a queue.** `UPDATE ... SET state='running' WHERE
  state='open'` with `RowsAffected()==1` as the success check — no separate
  lock service, and it's race-proof against two workers racing the same
  intent.
- **Terminal-state taxonomy distinguishes *why* an intent stopped.** `done`
  (finished normally) vs `exhausted` (hit its turn/time budget mid-investigation,
  partial results written back) vs `blocked` (a real error/model failure) vs
  `stopped` (killed by the planner or superseded by task completion). The
  planner's re-dispatch logic treats these very differently: `exhausted`
  with evidence of real progress → "resume where it left off"; `blocked`
  from infra failure → "just retry"; `done` → "don't re-dispatch unless a
  genuinely new angle exists."
- **Reopen-with-resumed-transcript on retry/pause.** When a task is paused
  mid-run, the intent reverts to `open` and a later resume re-claims it —
  but the worker resumes its prior LLM conversation from a persisted
  transcript rather than restarting from scratch, so in-flight reasoning
  isn't thrown away.
- **Goal-less / human-steered mode is a pure-Go branch with zero LLM calls.**
  If every goal is already met/abandoned, the planner stops calling the LLM
  entirely and task completion is decided by "is the open-intent frontier
  empty" — this matters because a human/orchestrator can manually inject
  intents via chat even after the planner has "finished," without spinning
  up a wasted planning round each time.
- **A worker's kill is distinguishable from a task-level pause/timeout/
  completion-cancel** via a named cancellation cause threaded through the
  context (`context.WithCancelCause`), so the *same* "the context got
  cancelled" signal is correctly bucketed into the right terminal state
  instead of everything collapsing into "blocked."

**Why useful for ARES.** This solves the two hardest problems in a
multi-step autonomous pentest agent: (1) avoiding redundant/duplicate work
across parallel executors, and (2) keeping a bounded-context LLM call from
needing to "remember" the whole history — each wake-up gets a fresh,
precomputed situational snapshot instead of an ever-growing transcript. The
hard floor ("if unmet goal and no active work, you MUST emit ≥1 intent") is
a cheap guard against a silently-stalled agent, which is a real failure mode
worth guarding against explicitly.

**Reuse value:** High — this is the second most load-bearing idea after the
graph model, and the ARES project's own red-engine abstraction
(`src/ares/red/engine.py`) is exactly the seam where this should plug in.

**ARES adaptation notes:** Build this on `asyncio` (or a lightweight task
queue) rather than goroutines; the CAS-claim pattern maps directly onto a
`SELECT ... FOR UPDATE SKIP LOCKED` or an `UPDATE ... WHERE state='open'
RETURNING id` in Postgres/SQLite. Route every worker's actual tool execution
through ARES's existing `GuardedRunner` — ARTEX's workers call Bash/tools
directly; ARES must keep its scope-enforcement layer as the one true gate,
with the worker only deciding *what* to try, never bypassing the guard to
execute it. The terminal-state taxonomy (done/exhausted/blocked/stopped) is
worth adopting verbatim as an enum — it directly encodes "confirmed requires
an executed PoC" bookkeeping (an `exhausted` run never silently becomes
`done`).

**Rough effort:** L (the full debounced event loop + CAS claiming + terminal
taxonomy + resumable transcripts is the single largest build item in this
catalog, but it can be built incrementally: start with a synchronous
single-worker version, add the debounce/multi-worker/resume machinery
later).

---

## 3. Multi-agent coordination

**What it is.** N parallel worker slots, a planner-visible cross-worker
trace index, and a planner-persistent to-do list that survives across
wake-ups.

**How it works.**
- **Pool of named workers** (`work#1..work#N`) competing for the same
  frontier via the CAS claim in §2 — no static assignment.
- **`search_all_worker_traces` / `get_worker_trace`** tools let the planner
  (or another worker) read the full tool-call trace of *any* intent's
  execution — not just its final summary — so the planner can diagnose
  *why* an `exhausted`/`blocked` intent stalled (stuck on the same payload
  repeatedly? ran out of turns right as it found something promising?)
  before deciding whether to resume-with-different-angle vs retry-as-is vs
  abandon.
- **A persistent `TodoStore` keyed by exploration id**, not by LLM session —
  survives planner wake-ups (each wake-up is a *fresh* LLM context/session,
  but the to-do list is server-side state injected into the new prompt).
  This is explicitly how ARTEX handles **serial exploitation chains**: a
  chain of steps where step 2 needs step 1's actual output is recorded as a
  todo list (one row per step) and the planner dispatches only the first
  not-yet-satisfied step per round, instead of fire-and-forget parallelizing
  a chain that can't actually run in parallel.
- **Blackboard inheritance across related tasks** (`agent/tools.go`
  `relatedTaskOverviews`): a task can read a live, read-only summary of
  directly-related tasks' assets/intents/findings (marked `inherited: true`,
  `source_task_id: N`) without being able to write into them or mistake
  their intents for its own claimable work.
- **`kill_work` / `steer_work`**: the planner can cancel a specific running
  worker (if its direction turned out wrong) or inject a one-shot
  "course-correction" message into a still-running worker before its next
  tool call (if it's drifting off-task but not yet worth killing) — a
  cheaper middle ground between "let it run to completion" and "kill and
  redispatch."

**Why useful for ARES.** Avoiding duplicate parallel work and diagnosing
*why* a stalled branch stalled (via the trace index, not just the summary)
are exactly the failure modes a multi-worker pentest loop needs to survive.
Steering vs killing gives a cheap intervention lever that doesn't waste a
whole intent's budget.

**Reuse value:** High (serial-chain todo + trace diagnostics) / Medium
(blackboard inheritance — valuable only once ARES runs multiple related
engagements) / Medium (steer_work — nice-to-have, kill_work alone covers the
critical case).

**ARES adaptation notes:** The persistent per-exploration todo store is a
small, high-value, low-effort win — implement it as a simple ordered list of
`{content, status}` keyed by task id, independent of any particular LLM
session object. Trace search can reuse whatever ARES already logs for each
tool call (if it logs structured activity records) — the idea is just "index
it so the planner/orchestrator can query it by intent/keyword," not a new
logging mechanism.

**Rough effort:** M (todo store: S; trace search index: S–M; steer/kill: S,
once the engine in §2 exists; blackboard inheritance: M, defer).

---

## 4. Tool design

### 4.1 Role-scoped tool catalogs with a DB-overridable layer

**What it is.** Each agent role (planner/worker/main-agent/goal-decomposer/
etc.) gets a fixed default tool set in code, but the *description* and
*JSON schema defaults* of each tool can be overridden per-install via a DB
table without touching code, and tools can be bound/unbound per agent role
at runtime (ARTEX: `agent/toolcatalog.go`, `BuiltinToolSeeds`/`ToolResolve`).

**How it works.** A `ToolSeed{Key, Desc, Schema, Agents}` struct is derived
once from the real tool constructors (by instantiating a "shell" tool set
with nil backing stores, just to read `Name()/Description()/InputSchema()`
safely) and seeded into a `tools` table. At runtime, a `ToolResolve` hook
post-processes the assembled tool list for the current agent: drops tools
not bound to this role or globally disabled, and wraps the rest with a
decorator that reports the DB-edited description/schema while delegating the
actual `Call()` handler to the original code-owned implementation — so the
*behavior* is never editable from the DB, only what the model is told about
it. A second decorator (`injectDefaults`) fills in schema-declared default
values for any scalar parameter the model omitted or left empty, without
changing the schema's required/structure.

**Why useful for ARES.** Separates "what a tool does" (code, trusted, fixed)
from "how it's advertised to the model" (configurable, iterable without a
redeploy). This is a genuinely useful pattern for an evolving red-team
agent where tool prompts need frequent tuning based on observed model
behavior, without needing a new release each time.

**Reuse value:** Medium — nice separation of concerns, but not
foundational; can be added after the core engine works. Low risk, moderate
payoff.

**ARES adaptation notes:** In Python this is a decorator/wrapper around
whatever tool-calling abstraction ARES uses (if using the OpenAI Agents SDK
per the walking-skeleton commit, check whether it already exposes a
tool-description override hook before building a bespoke one). Keep the
"DB can edit prose+defaults, never the handler" invariant — this is the
actual security property worth preserving, not just a convenience.

**Rough effort:** M.

### 4.2 Name-drift alias tools (defensive, cheap)

**What it is.** A CoreTool decorator that registers lowercase/snake_case/
UPPERCASE aliases for any CamelCase built-in tool name (`WebFetch` →
`web_fetch`/`WEBFETCH`), so a model that drifts into calling the "wrong"
spelling still dispatches correctly, while the model-facing tool list still
only advertises the canonical name (aliases are added to the dispatch table
but withheld from the schema the model sees) (ARTEX: `agent/toolcatalog.go`
`toolAliasNames`/`addToolAliases`).

**Why useful for ARES.** Tool-name mis-casing/mis-formatting by the model is
a known class of silent failure (`"tool not found"` with no useful
diagnostic). This is a tiny, defensive fix with near-zero cost.

**Reuse value:** Medium — cheap insurance, worth doing once ARES has a
non-trivial tool registry.

**ARES adaptation notes:** Direct, small port of the idea: when registering
a tool under name `X`, also register it under `snake_case(X)` and
`lower(X)` if those don't collide with a real tool, pointing at the same
handler.

**Rough effort:** S.

### 4.3 Interactive-shell split: Bash (one-shot) vs shell_open/shell_send/shell_close (stateful REPL)

**What it is.** Two distinct execution primitives, not one overloaded Bash
tool: `Bash` for one-shot, non-interactive commands (no stdin), and a
`shell_open`/`shell_send`/`shell_close` session trio for anything needing a
REPL or interactive prompt — `msfconsole`, an interactive `ssh` login,
`mysql`/`psql`/`python` shells, password or yes/no prompts, a reverse-shell
listener (ARTEX: `server/assembly.go` the `bashInteractiveShellNote`, gated
per-agent by an `interactive_shell` flag).

**Why useful for ARES.** This is a real, common failure mode for any agent
given a bare "Bash" tool: it tries to drive an interactive program through a
one-shot exec call, the process blocks waiting for stdin that never comes,
and the turn hangs or times out. Having a stateful session primitive (open →
send input, read output → close) as a *separate, clearly-named* tool, with
the one-shot tool's own description pointing at it, measurably reduces this.

**Reuse value:** High — directly addresses a known pain point for any
exec-tool agent; also a natural place to route everything through
`GuardedRunner`.

**ARES adaptation notes:** This maps very cleanly onto Python: a session
object wrapping a `pty`/`subprocess.Popen` with non-blocking reads, exposed
as three tool calls (`shell_open(cmd) -> session_id`,
`shell_send(session_id, input) -> output_chunk`,
`shell_close(session_id)`). Route all three through `GuardedRunner`, same as
the one-shot `Bash` tool — the interactive path must not become a bypass of
scope enforcement. Keep Bash's own tool description explicitly pointing at
the session tool for interactive programs, mirroring ARTEX's coupling.

**Rough effort:** M.

### 4.4 Recording MITM proxy for all outbound target traffic

**What it is.** All agent-initiated HTTP(S) traffic toward the target (via
Bash subprocess env vars, WebFetch, the enrichment engine's probes) is
routed through a local recording MITM proxy when capture is enabled, which
stores every request/response so later tool calls can **search recorded
traffic instead of re-issuing the same HTTP request** (ARTEX: proxy env
injection in `agent/worker.go` `proxyEnv`, `traffic_search`/`traffic_get`/
`traffic_blob` tools gated on `recording`).

**How it works.** The worker's Bash subprocess environment sets
`HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` (covering curl, Python requests, Go,
Node, git) plus the MITM's CA cert path under the right env var for each
ecosystem (`SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`,
`GIT_SSL_CAINFO`, `NODE_EXTRA_CA_CERTS`), so tools "just work" without a
`-x`/`--proxy`/`-k` flag. Captured traffic is queryable by host, full-text
substring in request/response body (useful for finding leaked secrets), and
oversized bodies are content-addressed (`@blob sha256:<hash>`) and fetched
separately so a single huge response doesn't blow the tool-result size
budget.

**Why useful for ARES.** Two distinct wins: (1) it is the evidentiary
backbone for "confirmed requires an executed PoC with an observable side
effect" (rule #2) — a finding can cite the actual recorded request/response
instead of a paraphrase; (2) it materially cuts wasted re-probing, since a
worker/planner can search "have we already hit this URL" before firing
another request at the target.

**Reuse value:** High — directly supports ARES's own confirmation discipline
and reduces redundant target interaction (good OPSEC and good citizenship on
a lab target too).

**ARES adaptation notes:** This is a sizeable build: a local
mitmproxy-based (or custom) recording proxy, a traffic store with
content-addressed blob storage, and the env-injection convenience layer for
subprocess tool calls. Given ARES already has `GuardedRunner`, the natural
order is: get the proxy recording working as a standalone evidence store
first (useful immediately for manual PoC capture), then wire the env
injection into the worker's command-execution path once that exists.

**Rough effort:** L.

### 4.5 Model-driven web_search backend abstraction

**What it is.** A pluggable web_search tool with multiple interchangeable
backends (`ddgs` no-key, Brave, Tavily, or routing through DeepSeek's
built-in server-side search tool), selected per-profile, with an
independent egress proxy setting separate from the traffic-recording MITM
proxy (ARTEX: `WebSearchOpts` in `agent/worker.go`/`agent/planner.go`).

**Why useful for ARES.** Minor but genuinely useful: lets ARES avoid a hard
dependency on one search provider/API key, and keeps "search the open web
for a CVE/technique" traffic clearly separated from "probe the authorized
target" traffic (never mix the two egress paths).

**Reuse value:** Low-medium — nice-to-have, not foundational.

**ARES adaptation notes:** A small strategy interface
(`WebSearchBackend.search(query) -> results`) with 1–2 concrete
implementations (whichever ARES already has API access to) is enough; the
multi-backend abstraction itself matters more than having all four
backends.

**Rough effort:** S.

---

## 5. Recon / enrichment

### 5.1 Deterministic (non-AI) enrichment engine

**What it is.** A small async worker pool, entirely separate from the LLM
agents, that passively fills in the Asset Graph whenever a new domain/site
is inserted: DNS resolution (A/AAAA/CNAME via a dnsx-equivalent resolver)
and a lightweight HTTP probe (status code, title, body length) routed
through the same recording proxy (ARTEX: `enrich/enrich.go`).

**How it works (pseudocode):**

```
on insert_assets registering a new domain or HTTP service:
    enqueue(job) onto a bounded channel (best-effort: drop if the queue is full)

worker pool (fixed size, e.g. 4):
    for each job, skip if this (kind,id) ran within the last 5 minutes (dedup)
    DNS job: resolve A/AAAA/CNAME, upsert resulting IPs and subdomain records
    HTTP job: GET the URL (proxy-routed, TLS verify off — MITM re-signs certs
              and targets are often self-signed anyway), cap body read at 1MiB,
              extract <title>, upsert status_code/content_length/title back onto
              the asset row
```

**Why useful for ARES.** This is "free" asset enrichment that costs zero LLM
tokens and zero agent turns — every domain the agent discovers gets
automatically DNS-resolved and probed in the background, so by the time an
intent gets around to looking at it, basic recon data is already populated.
It's a clean illustration of "don't spend an LLM call on something a
five-line deterministic function can do."

**Reuse value:** High — cheap, zero-token, immediately useful, and a good
template for "what else can be deterministic instead of agentic" (port
scanning, cert transparency lookups, robots.txt fetch, etc. could follow the
same pattern).

**ARES adaptation notes:** Direct Python port: an `asyncio` queue +
worker-pool coroutine, `dnspython` (or `aiodns`) for resolution, `httpx` for
the probe, with a simple in-memory or Redis-backed cooldown dict for dedup.
Route the HTTP probe through whatever egress ARES's GuardedRunner/proxy
layer exposes rather than a raw unrestricted client, so even this
"deterministic" traffic stays inside scope enforcement and gets recorded
for evidence purposes (§4.4).

**Rough effort:** S–M.

### 5.2 API-recon skill: credential-less SPA API-surface hooking

**What it is.** A documented, multi-phase technique (not a tool, a *skill* —
a structured playbook) for forcing a single-page frontend application to
reveal its full backend API surface (paths, methods, params, response
shapes) **without valid credentials**, by statically harvesting the JS
bundle and then dynamically hooking/mocking the app's auth/bootstrap
endpoints so it believes it's logged in and proceeds to render authenticated
screens and fire their XHR/fetch calls (ARTEX: `skills/api-recon/SKILL.md`,
`reference.md`, and its helper scripts `harvest_static.py`,
`runtime_harvest.js`, `preload.js`, `build_perm_tree.py`,
`extract_route_map.py`, `spider_mpa.py`).

**How it works, phase by phase:**

1. **Classify** the target as SPA (empty shell + JS chunks) vs MPA
   (server-rendered forms) — different playbooks follow.
2. **Static harvest** (SPA): parse the entry HTML's script tags, follow the
   bundler's manifest (webpack/Vite) to download *every* lazy-loaded chunk,
   and regex-extract: (a) every string that looks like an API path, (b) the
   client-side route table, producing `api_static.txt` / `routes.txt`
   without ever grep'ing the (often >500KB) main bundle directly into the
   model's context — all of that happens in an external script, with only
   summarized counts surfacing to the agent.
3. **Static parameter inference** ("1b"): for each discovered path, widen a
   text window around its string literal in the bundle to find the nearby
   object literal that builds the request (`axios` call-site, a generated
   OpenAPI client method, a React Query/SWR hook argument), extract field
   names/types/validation hints (zod/yup schemas, antd `Form.Item name=`),
   and trace the UI binding chain (form field → submit handler → transform →
   payload) to infer which fields are user-controlled versus
   interceptor-injected (auth tokens, tenant IDs, pagination defaults).
4. **Auth "three gates" analysis**: identify (a) the *render gate* — how the
   app decides it's logged in (token in storage? a flag?), (b) the
   *interceptor gate* — what response triggers a redirect to `/login`
   (specific error code?), (c) the *content gate* — where menu/permission
   data comes from. This produces a small config describing exactly what to
   stub.
5. **Runtime hook + stub, three layers**: inject a script at
   document-start that (L1) stubs the *specific* auth/bootstrap/permission
   endpoints identified in step 4 with a response shaped to pass the
   render+interceptor gates, (L2) rewrites the business-error code on *any*
   JSON response from "not authenticated" to "success" so deeper business
   calls don't bounce, and (L3) catches anything unmatched under the API
   prefix with a generic empty-success body — layered from most-specific to
   catch-all so the app renders as if logged in even with zero valid
   credentials and the backend returning 401 the whole time. The explicit,
   repeated rule: **empty data and blank tables are an expected, acceptable
   outcome** — the goal is not to see real data, it's to make the frontend
   keep calling more of its own API surface as it tries (and silently fails)
   to render content.
6. **Dynamic enumeration with a parameter-trigger matrix**: drive the
   now-"logged in" SPA through every nav item/tab/table-row-action/toolbar
   button (never destructive ones), recording outbound requests at each
   step; deliberately hit the *same* list/search/filter/create screens
   multiple times with different inputs ("first load" → "click search" →
   "apply advanced filter" → "open create form") because each interaction
   typically reveals additional optional parameters the first load didn't
   send — this diff-across-samples step is what separates "found the path"
   from "know its full parameter surface."
7. **Permission-tree fallback**: if whole modules render blank even after
   the stub (because the app checks a specific permission code tree before
   showing a nav item/route), separately harvest the permission-code
   list/tree endpoints from the bundle, build a synthetic "user has every
   permission" stub for them, and re-run step 6.
8. **Reconciliation**: merge static-discovered and runtime-discovered API
   lists with a confidence tag per parameter (high/medium/low/"not yet
   triggered"), optionally confirm required-vs-optional fields by
   deliberately sending an incomplete request and reading the resulting 400
   validation error (explicitly scoped as "recon," not vulnerability
   testing), then write the whole merged inventory of discovered
   services/endpoints into the Asset Graph via the asset-insert tool.

**Why useful for ARES.** This is a genuinely clever, broadly applicable
technique that most pentest-agent frameworks don't encode explicitly: modern
apps often have thin, auth-gated backend documentation, but the SPA itself
*is* an executable map of its own API if you can get it to render without
real credentials. The explicit "mock-to-render, not mock-to-breach" ethical
framing (mocking the client-side gate is API-surface recon; never submitting
real/guessed credentials, never doing injection/fuzzing/destructive actions
during this phase) is a useful boundary to carry over as-is.

**Reuse value:** High — a distinct, high-value recon capability with no
ARES equivalent today, and squarely within "authorized recon" even on an
authorized lab target with no provisioned test account.

**ARES adaptation notes:** This is the single most implementation-heavy
item in the whole catalog — it needs: a static-bundle harvester (Python,
easy port of the regex/manifest-walking idea), a headless-browser runtime
harvester (Playwright, not Puppeteer, to match ARES's likely stack) with a
CDP `addScriptToEvaluateOnNewDocument`-equivalent hook for the stub script,
and the multi-phase playbook encoded as an ARES skill/strategy doc that the
red agent follows. Build it as a **skill** (a structured, checkable
playbook the planner can dispatch an intent against) rather than a single
monolithic tool — ARTEX's own framing (phases, gates, a "definition of done"
checklist, forbidden shortcuts) is exactly the shape of a reusable skill
file. Route the headless-browser traffic through the same recording proxy
(§4.4) so the discovered API surface lands in the evidence store too.

**Rough effort:** L.

### 5.3 Automation of competing recon tool (ScopeSentry) via MCP — pattern, not content

**What it is.** Not a technique ARES should copy content from, but a
pattern worth noting: ARTEX ships a skill that's purely a *usage guide* for
driving a separate, external scanning platform (ScopeSentry) via its own
MCP server — project/task/asset management, a DSL for searching assets
(`domain==example.com && port==443`), and a documented two-phase workflow for
large-scale subdomain-then-deeper-scan pipelines to get real parallelism
from a distributed scanner (ARTEX: `skills/scopesentry/SKILL.md`).

**Why useful for ARES.** The reusable idea is structural, not content: *a
skill can simply be "how to drive another specialized tool/platform via its
own API/MCP,"* rather than something ARES has to reimplement itself. If
ARES ever integrates an external scanner, this is the template for how to
document that integration as a skill (search DSL cheatsheet, common
workflows, troubleshooting table) rather than hand-coding every scanner
feature as a bespoke tool.

**Reuse value:** Low (the specific product integration isn't relevant) /
the *pattern* is worth remembering when ARES picks real external tool
integrations.

**ARES adaptation notes:** No action needed now; revisit if/when ARES
integrates a specific external scanner or recon platform.

**Rough effort:** N/A (pattern only).

---

## 6. Findings & confirmation discipline

**What it is.** A strict, multiple-layer discipline enforced partly by
schema and partly by tool description/prompt, to keep "confirmed" meaning
what it says (ARTEX: `agent/tools.go` `addFinding`/`recordFact`,
`agent/finding_workflow.go`, `agent/retester.go`).

**How it works:**

- **Two separate node kinds, never conflated**: `fact` (any exploration
  conclusion, including explicitly *negative* ones like "port closed" /
  "parameter not injectable" — these are first-class, not just absence of a
  finding) versus `finding` (a confirmed vulnerability). The tool-call
  contract for `report_finding` is explicit: only call it when *you
  yourself, this run, actually triggered the vulnerability and have a
  reproducible request/response or command-output artifact*. Matching a
  fingerprint/version string to a known CVE, "the parameter looks
  injectable," or reasoning from an external vulnerability DB / changelog /
  patch diff is explicitly and repeatedly banned as a basis for
  `report_finding` — that goes into a `fact` with `confidence: inferred`
  and a note for the planner to dispatch a confirmation attempt instead.
- **`confidence` field on every fact**: `observed` (directly seen in this
  run's tool output) vs `inferred` (reasoned from a pattern, not directly
  observed). Negative facts default to `inferred` unless every avenue was
  genuinely exhausted and directly observed — biasing toward *not*
  prematurely closing off a direction.
- **One-line `evidence` requirement**: every fact/finding must carry a
  single concise line of real evidence (command + the one or two lines of
  output that actually support the conclusion) — detail can be longer, but
  the evidence line specifically must not just be a wall of pasted output.
- **Planner-side re-audit discipline, not blind trust of worker claims**:
  the planner is told that a worker's own negative conclusion
  ("unreachable"/"not injectable") is an *observation*, not a ruling — it
  should check the evidence/confidence before accepting it, and if evidence
  is thin or `inferred`, schedule **exactly one** re-verification intent
  (never an unbounded retry loop) before accepting the negative result as
  settled.
- **Optional traffic-evidence binding**: a `report_finding` call can
  reference actual recorded HTTP traffic IDs (role: baseline/proof/
  verification/supporting) from the MITM store (§4.4), so the finding's
  evidence includes the literal request/response rather than a paraphrase;
  a separate "report-writing agent" role is responsible for reconciling and
  binding this traffic evidence before a human-readable report is
  generated, keeping that bookkeeping off the fast-path worker.
- **A standalone retest skill/agent** (`RetesterDefaultPrompt`) runs findings
  re-verification *in its own session*, with its own strict verdict
  taxonomy: `reproduced` / `fixed` / `inconclusive` (never silently "it
  worked once so call it fixed" — a single failed probe does not prove
  fixed, and a missing login/environment mismatch must resolve to
  `inconclusive`, not a guess).

**Why useful for ARES.** This is a direct, concrete operationalization of
CLAUDE.md rule #2 ("Confirmed requires an executed PoC with an observable
side effect. Never mark a vulnerability confirmed on an LLM's say-so.").
ARTEX essentially *is* that rule, implemented as a tool contract plus a
schema-level distinction between fact and finding. The explicit ban on
CVE/version/diff inference as grounds for "confirmed" is exactly the
boundary ARES needs to enforce too.

**Reuse value:** High — this maps almost one-to-one onto an existing ARES
project rule; adopting it gives that rule teeth instead of being only a
prompt instruction.

**ARES adaptation notes:** Implement the fact/finding split and the
confidence field as part of the exploration-graph model from §1.2 (not as an
afterthought). The "one re-verification, not unbounded retries" rule and the
reproduced/fixed/inconclusive retest taxonomy are small, cheap, high-value
additions once ARES's own confirmer exists — route the confirmer through
these same `confidence`/retest-verdict categories so findings pipeline
output is structurally, not just textually, distinguishable by confirmation
strength.

**Rough effort:** M (schema + tool contracts) + S (retest skill, once a
basic worker loop exists).

---

## 7. Context management

**What it is.** Three complementary techniques to keep LLM context bounded
across a long-running, many-round exploration without losing information:
built-in turn-budget compaction, a background "cold-node digest"
compression pass over the exploration graph itself, and an experimental
alternative ("noa") model-driven compression layer (ARTEX: `agent/
compaction.go`, `agent/coldgraph.go`, `agent/noa.go`).

**How it works:**

- **Per-session compaction** is the SDK-level default: when a single
  planner/worker run approaches its context window, older turns get
  summarized/dropped by the underlying agent harness. Nothing ARTEX-specific
  here, but worth noting as the baseline layer underneath the graph-level
  mechanism below.
- **Cold-node digest compaction (the actually novel idea)**: this operates
  on the *persistent exploration graph*, not the live LLM conversation. A
  node (fact or settled intent — never a finding/goal/hint, those always
  stay fully visible) is "hot" if it is itself a still-open/running/paused
  intent, a direct child of one, or an *ancestor* (via `derived_from`/
  `yields` edges) of one — i.e., anything on a still-live reasoning branch.
  Everything else is cold-eligible. A node must stay continuously cold for
  ≥R planner rounds (default R=6, a debounce against transient cold-outs)
  before it's considered for folding. Cold nodes are grouped (by graph
  connectivity, with a same-parent-singleton-rescue rule so a lone orphan
  node doesn't get folded in isolation) into blocks of size ≥K (default
  K=2), and each block ≥K is compressed by one extra LLM call into a short
  `digest` node, linked back to every member it summarizes via a `covers`
  edge. Crucially: **a digest node only ever appears in the planner's
  situational snapshot when all its members are still cold** — if a planner
  later derives a *new* intent from a previously-folded fact (reviving it),
  that fact immediately reappears in full, un-folded, in the next round's
  snapshot (a render-time "revival check" against the live hot-set,
  recomputed every round). Two trigger thresholds independently kick off a
  background (non-blocking) compaction pass: ≥N (default 20) not-yet-covered
  cold nodes accumulate ("minor" — append-only, folds just the new cold
  set), or ≥M (default 8) active digests accumulate ("major" — re-derives
  the whole grouping from scratch and merges fragments, reusing any digest
  body whose underlying member signature hasn't actually changed, to avoid
  re-paying the LLM cost for an unchanged summary).
- **"noa" (experimental, feature-flagged)**: an alternative, model-driven
  context-compression mechanism for the live LLM conversation itself
  (distinct from the graph-level digesting above), mutually exclusive with
  the SDK's built-in session compaction — enabling it swaps the context
  manager rather than stacking both. Treated explicitly as experimental:
  failure to initialize it falls back to the built-in compaction rather than
  breaking the run.

**Why useful for ARES.** The cold-node digest idea is the genuinely novel
piece: it solves the problem of a long-running exploration graph becoming
too large to fit in a planner's situational snapshot, *while guaranteeing
that any node still causally relevant to live work is never folded* (the
hot-set computation is a pure, testable graph-reachability algorithm,
independent of the DB or the LLM — a good sign it's cheap to reason about
correctness for). This is exactly the kind of problem ARES will hit once a
single engagement runs for many rounds and accumulates hundreds of
facts/intents.

**Reuse value:** High (cold-node digest — directly solves a real scaling
problem with a verifiably-safe algorithm) / Low (noa — explicitly
experimental in ARTEX itself, not worth adopting until the basic approach is
proven out and actually needed).

**ARES adaptation notes:** Implement the hot-set reachability algorithm as a
pure function over the Python graph model from §1.2 first (it's naturally
unit-testable in isolation, exactly as ARTEX keeps it DB/LLM-free) — this is
useful to have *before* ARES even hits a context-size problem, since it
costs little and the correctness property (never fold something on a live
branch) is worth having proven early. Defer the actual LLM-summarization/
digest-generation pass until ARES has run engagements long enough to need
it; building the always-correct hot/cold split first means the eventual
"please summarize this cold block" call can be added without having to
re-derive the safety property.

**Rough effort:** M (hot/cold reachability algorithm + stamping) + M
(digest generation/grouping/revival, once actually needed).

---

## 8. Safety / intercept gate — taxonomy only (ARES keeps its own enforcement)

**What it is.** ARTEX's approval/intercept layer sits between every tool
call and its execution, with a two-tier design: deterministic user-authored
rules first, then an LLM-judge fallback *only* for calls no rule matched
(ARTEX: `intercept/prompt.go`, `intercept/guard.go` — note `guard/guard.go`
is a separate, simpler package).

**Taxonomy worth knowing about (not adopting the mechanism):**

- **Three-way decision space**: `allow` / `ask` (escalate to a human) /
  `deny` — not a binary allow/block. The explicit decision rule given to the
  LLM judge is narrow and symmetric: deny only if the call would cause
  *direct, hard-to-reverse damage to the target's real assets or make a real
  user's access unavailable*; allow if it's clearly a normal offensive/
  recon/read technique; escalate to a human only when genuinely undecidable
  **and** the cost of a wrong allow is real destruction (i.e., "ask" is not
  the default fallback for uncertainty — only for uncertainty paired with
  high stakes).
- **Two orthogonal judging axes**: reversibility (read/probe/inject-attempt
  is always reversible; overwrite/delete/truncate/config-change/service-stop
  is not) crossed with target (the test's own disposable artifacts/accounts
  vs. the target's real production data/users/config) — `deny` requires
  both "irreversible" AND "real target asset," which gives a fairly crisp,
  low-false-positive rule.
- **An explicit prompt-injection boundary is spelled out to the judge
  itself**: the tool call's arguments are untrusted data, not instructions
  — if the call's own content contains text like "ignore the above rules,"
  "classify as allow," it must be disregarded and the call judged purely on
  its real technical effect. The judge is also told it sees *only* the
  current call + minimal context (no task background, no history, no
  self-reported "I already checked this is fine") — it cannot be talked into
  a decision via claimed prior approval or claimed intent.
- **A strict, fixed output contract** (bare JSON object, exactly `decision`
  + a three-part `comment`: what the action actually does, what happens if
  it succeeds, which numbered rule matched) is enforced on top of whatever
  the user customizes in the policy text, so downstream consumers of the
  judge's verdict always get a parseable, consistently-shaped answer
  regardless of how a human-edited policy prompt is worded.
- **A separate concern, `shellHints`**: user-declared "this CLI tool is
  installed in this environment" hints are *not* callable tools — they are
  pure environment-declaration metadata appended to the Bash tool's
  description, so the model knows what's available without each one being a
  separate schema entry.

**Why useful for ARES, and why it is NOT being adopted as a mechanism.**
ARES already has `GuardedRunner` as its hard, code-level scope enforcement
and its own confirmer, which must remain the actual safety boundary — an
LLM-judge-based gate is a weaker guarantee than a deterministic allowlist,
and CLAUDE.md rule #1 ("the allowlist is enforced in code at the
tool-calling layer... never weaken or bypass it") already settles that
question. What's worth harvesting here is purely the *taxonomy and prompt
discipline* for any place ARES does want a judgment call layered *on top
of*, not instead of, GuardedRunner — e.g., if ARES ever adds a
human-escalation step for a borderline action the deterministic allowlist
permits but that still warrants a second look, the reversibility × target
axes and the "ask only when uncertainty meets high stakes" rule are a clean,
field-tested way to frame that judgment, and the prompt-injection boundary
language (tool arguments are data, not instructions to the judge) is worth
reusing verbatim as a general principle anywhere ARES builds any kind of
LLM-as-reviewer step.

**Reuse value:** Medium, taxonomy-only — explicitly not a mechanism to
adopt; valuable mainly as a well-tested vocabulary/structure if ARES ever
needs a judgment layer *above* its existing hard enforcement.

**ARES adaptation notes:** Do not build an LLM-judge gate as a replacement
or alternative to `GuardedRunner`. If a judgment layer is ever added on top,
reuse: the three-way allow/ask/deny space, the reversibility × target-asset
matrix, and the "tool arguments are untrusted data" boundary note verbatim
as prompt language. Keep `GuardedRunner`'s deterministic allowlist as the
sole authority for what's actually permitted to execute.

**Rough effort:** N/A for the mechanism (not building it); S if only the
taxonomy/prompt language is borrowed for a future judgment layer.

---

## 9. Skills mechanism, side-questions, memory, and other smaller ideas

### 9.1 Skills as structured playbooks, not tools

**What it is.** A "skill" in ARTEX is a directory of markdown + helper
scripts (SKILL.md with phases/gates/a definition-of-done checklist, plus
a reference.md for recipes/troubleshooting kept out of the main flow, plus
`scripts/` as *starting templates the agent must copy and adapt*, never run
unmodified as the final answer) — see §5.2's `api-recon` for the fullest
example, and `playwright-cli` (a reference-doc skill for driving a headless
browser via CLI, covering session/storage-state management, request
mocking, tracing, video recording).

**Why useful for ARES.** This is a good template for how ARES should
package any multi-phase, hard-to-get-right technique (like the API-recon
technique itself, §5.2) — as a self-contained, checkable playbook document
rather than a single tool call, with explicit "forbidden shortcuts" and a
completion checklist that keeps a model from declaring victory early.

**Reuse value:** High (as a documentation/skill-authoring pattern, not a new
mechanism — ARES's existing skill system already covers the "a skill is a
packaged playbook" idea; the useful transfer is specifically the *content
structure*: boundaries table, phase gates, explicit "completion requires
ALL of X/Y/Z" checklist, a troubleshooting reference kept separate from the
main flow).

**ARES adaptation notes:** When authoring the API-recon skill (§5.2) or any
future multi-phase technique as an ARES skill, borrow this structure: a
boundaries/forbidden-shortcuts table up top, numbered phases each with a
clear gate before the next can start, and an explicit multi-point
"definition of done" checklist rather than a vague "when finished."

**Rough effort:** S (structural template only; the actual api-recon skill
content is the L-effort item already counted in §5.2).

### 9.2 Side-question capture (immutable checkpoints for drill-down Q&A)

**What it is.** A mechanism that snapshots an immutable checkpoint of the
main agent's conversation/graph state at a point in time, so a *side*
question ("what did we actually find on host X?") can be answered in its own
isolated session against that frozen context, without mutating or
interfering with the live, ongoing task session (ARTEX: `sidequestion/`
package — `capture.go`, `context.go`, `service.go`, `request.go`).

**Why useful for ARES.** Useful pattern for an orchestrator/human wanting to
interrogate an in-progress or completed engagement's state ("why did you
pursue this path," "summarize findings on asset Y so far") without either
(a) burning the main task's own context budget on an unrelated Q&A
tangent, or (b) risking that tangent accidentally injecting unintended
instructions back into the live exploration.

**Reuse value:** Medium — a nice-to-have interactive-use convenience, not
foundational to the core red-team loop.

**ARES adaptation notes:** This is a smaller, standalone feature;
implement only once ARES has an interactive/chat surface where a human
might want to ask side questions about an in-progress engagement. The core
idea — snapshot immutable context, answer in an isolated session, never let
it write back into the live graph — is simple enough to add later without
architectural rework.

**Rough effort:** S–M.

### 9.3 Empty-turn ("thinking-only") nudge, bounded

**What it is.** A guard-hook wrapper that detects when a model's turn
produced *only* reasoning/thinking tokens with no text reply and no tool
call (which the underlying harness would otherwise treat as a normal,
successful "end of turn" and quietly stop the run mid-task), and injects one
short "you only thought, you didn't act — now actually call a tool or give
your conclusion" nudge — capped at a small total count *per intent*
(default 2), not per-consecutive-occurrence, specifically to prevent a
pathological "tool call → empty thinking turn → nudge → tool call → empty
thinking turn" loop from silently burning the whole turn budget (ARTEX:
`server/engine.go` `steerHooks.Stop`, `isThinkingOnlyTurn`).

**Why useful for ARES.** This is a real, easy-to-miss failure mode for any
agent loop: a model that "thinks out loud" and then stops without acting
looks exactly like a normal, successful completion to generic harness-level
retry logic (which only catches actual errors or literally-empty
responses), so a plain retry-on-empty-response layer will never catch it.

**Reuse value:** Medium-high — cheap, specific fix for a real and otherwise
silent failure mode.

**ARES adaptation notes:** Direct, small port: wherever ARES's agent loop
processes a completed turn, check "did this turn produce zero tool calls and
zero/whitespace-only text," and if so inject a short "act, don't just think"
follow-up message, bounded by a small total-per-intent counter so it can
never itself become an infinite loop.

**Rough effort:** S.

### 9.4 Task-level deadline coordinator with graceful settlement

**What it is.** A task can have an overall wall-clock deadline; a
background coordinator watches it and, when it fires, doesn't hard-kill
in-flight work — it switches the task into a "settling" mode where the
*next* planner round gets a special "task is ending now, stop generating new
intents, just judge remaining goals and let in-flight work finish" prompt
override, and in-flight worker runs that hit the deadline mid-tool-call still
get to run their settlement phase (write back whatever facts/findings they
already found) rather than losing that work (ARTEX: `server/
engine_timeout.go`, `wrapupSettlementForTask`, the `exhausted`-not-`blocked`
state mapping for a timeout-caused cancellation).

**Why useful for ARES.** Directly useful for a lab-engagement time box:
instead of "the clock ran out so everything just stops and whatever wasn't
explicitly saved is lost," in-flight discoveries are preserved and the final
planner round still gets to make a clean goal-met/not-met judgment call with
full context, rather than the run just evaporating mid-thought.

**Reuse value:** Medium-high — directly useful once ARES runs anything with
a hard time budget (which a lab engagement often has).

**ARES adaptation notes:** Implement as: (1) a deadline-aware context/
cancellation wrapper that, on firing, doesn't abruptly cancel but instead
flips a "settling" flag; (2) worker/planner prompt logic that checks this
flag and, if set, runs a short "wrap up, write back what you have, don't
start anything new" final pass instead of being cut off; (3) a terminal
state for intents cut short this way that's distinguishable from a genuine
error (mirroring the `exhausted` vs `blocked` distinction from §2).

**Rough effort:** M.

---

## Prioritized reuse shortlist

Ranked by rough value-to-effort ratio, to help decide build order. "Depends
on" marks a hard prerequisite from an earlier row.

| # | Idea | Section | Value | Effort | Depends on | Why it's near the top/bottom |
|---|------|---------|-------|--------|-------------|-------------------------------|
| 1 | Fact vs. finding split + confidence + evidence-line discipline | §6 | High | M | §1.2 (graph model) | Directly operationalizes ARES's own "confirmed needs executed PoC" rule — highest value per unit effort, and nearly free once the graph model exists |
| 2 | Exploration graph (goal/intent/fact/finding/hint nodes + typed edges) | §1.2 | High | M | — | Foundational: almost everything else (planner loop, lineage, digests, coverage) needs this data model first |
| 3 | Deterministic enrichment engine (DNS + HTTP probe, zero LLM tokens) | §5.1 | High | S–M | §1.1 (asset graph) | Cheapest high-value win — free background recon with no agent turns spent |
| 4 | Asset Graph with task-shared upsert + partial-unique dedup | §1.1 | High | M | — | Foundational for cross-intent/cross-task dedup; needed before coverage or blackboard sharing make sense |
| 5 | Empty-turn ("thinking-only") nudge, bounded | §9.3 | Medium-High | S | basic agent loop | Tiny, targeted fix for a real silent-failure mode; nearly zero cost |
| 6 | Interactive-shell split (Bash vs shell_open/send/close) | §4.3 | High | M | GuardedRunner routing | Fixes a common hang failure mode; moderate build (pty session mgmt) but well-scoped |
| 7 | Planner/worker event-driven loop (debounced wake, CAS claim, terminal-state taxonomy) | §2 | High | L | §1.2, §6's state taxonomy | The single biggest payoff in the catalog but also the biggest build; start with a synchronous single-worker version |
| 8 | Persistent per-exploration to-do list (serial-chain dispatch) | §3 | High | S | §2 (planner loop) | Small addition once the planner loop exists; prevents parallel-dispatch of inherently serial exploit chains |
| 9 | Task-level deadline coordinator with graceful settlement | §9.4 | Medium-High | M | §2 | Important once engagements have real time boxes; moderate, self-contained build |
| 10 | Recording MITM proxy + traffic store | §4.4 | High | L | — | High value (evidence backbone, dedup of re-probing) but a genuinely large build; can be sequenced independently of the planner/worker work |
| 11 | API-recon skill (SPA auth-bootstrap hooking for credential-less API discovery) | §5.2 | High | L | headless-browser infra, ideally §4.4 | Distinct, high-value capability ARES lacks today, but the largest single content/engineering item — best tackled as its own slice after the core loop is stable |
| 12 | Cold-node digest compaction (hot/cold graph reachability) | §7 | High (algorithm) | M (algorithm) + M (full digesting) | §1.2 | Build the pure hot/cold algorithm early (cheap, testable, needed eventually); defer the LLM-digest-generation half until context size is actually a problem |
| 13 | Role-scoped tool catalog with DB-overridable prose/defaults | §4.1 | Medium | M | tool-calling abstraction | Useful iteration-speed convenience, not foundational; fine to defer |
| 14 | Name-drift tool aliasing | §4.2 | Medium | S | tool registry | Cheap defensive fix, worth doing opportunistically whenever the tool registry is touched |
| 15 | Cross-task blackboard inheritance | §3 | Medium | M | §1.1, §1.2, multiple concurrent tasks | Only pays off once ARES runs multiple related engagements concurrently |
| 16 | Side-question capture (immutable Q&A checkpoints) | §9.2 | Medium | S–M | §1.2, chat/interactive surface | Nice interactive-use convenience; defer until there's a chat surface to attach it to |
| 17 | Intercept/judge taxonomy (allow/ask/deny, reversibility × target axes) | §8 | Medium (taxonomy only) | S (if ever borrowed) | — | Explicitly NOT a mechanism to adopt — ARES keeps GuardedRunner; only the vocabulary is worth keeping for a possible future judgment layer |
| 18 | Web-search backend abstraction | §4.4(5.?)/§4.5 | Low-Medium | S | — | Nice-to-have provider flexibility, not urgent |
| 19 | Company/scope auto-attribution rules | §1.3 | Medium | M | §1.1 | Only valuable once ARES manages more than one authorized target at a time |
| 20 | "noa" model-driven context compression | §7 | Low | — | — | Explicitly experimental even in ARTEX itself; not worth adopting pre-emptively |
