# Design

## Context

See [proposal.md — Why](proposal.md). The asset-layer API already exists and is ARTEX-faithful
(QA audit: 129 passed) — `Store.upsert_asset(asset_type, attrs, task_id)` (dedup on each type's
natural key, attribute union/COALESCE), `Store.add_anchor(node_id, asset_id)`, and the
`assets` / `asset_tasks` / `exploration_anchors` tables. The only gap is that the **live loop
never calls them**. The live loop is `SdkReActEngine` (ADR-0014, OpenAI Agents SDK), whose
`_GraphRecorder.record_probe` already creates an intent, grounds it, and records the observed
fact per `run_command`. This change extends exactly that seam. `build_digest` (ADR-0015 / G3b)
already assembles the per-round context; a coverage line is additive there.

Natural keys (from `graph/identity.py`): `endpoint (url, method)`, `service (url)`,
`subdomain (host)`, `root_domain (domain)`, `ip (ip)`. `validate_asset` rejects implausible
registrations, so the extractor must emit well-formed attrs or skip.

## Goals / Non-Goals

**Goals.** Populate the asset graph + anchors from executed probes; compute and surface
coverage; keep the extractor a pure, independently tested function; leave scope enforcement
and the exploration-layer behavior unchanged.

**Non-Goals (design-level).** No change to the loop architecture (no planner/worker). No new
runtime dependency — extraction uses only the stdlib (`urllib.parse`, `re`, `shlex`). No HTTP
client added for enrichment. No SQLite journal-mode change here (the live UI follow-up owns
concurrent external reads). No seeded scope-asset inventory (see Decision 2).

## Decisions

### Decision 1 — How a probe becomes assets: parse the command string (chosen)

The agent's `run_command(command, target)` takes a free-form shell string (often `curl`,
sometimes a `for` loop over ids). We must turn that into typed asset registrations.

- **Option A — parse the command string (CHOSEN).** Extract every `http(s)://…` URL from the
  `command` (regex), plus the `target` argument as a fallback base; derive method from
  `-X/--request <M>` (default `GET`); from each URL derive endpoint `(url, method)`, service
  (scheme://host[:port]), subdomain (host), root_domain (registrable domain). Pure, no network.
- **Option B — parse the observation (HTTP response).** Read status/headers/paths out of the
  tool output. Rejected as *primary*: our observation is `"[exit N] <stdout>"`, not a parsed
  HTTP response; reliably recovering the requested URL/method from arbitrary stdout is harder
  and lossier than reading the command that caused it. (We still fold in the exit/status as an
  attribute when cheaply available.)
- **Option C — structured tool contract.** Change `run_command` to require the model to pass
  `url`/`method`/params explicitly. Rejected: it burdens the model, invites it to *misdeclare*
  what it hit (decoupling the asset record from what actually ran), and changes a stable tool
  surface. The command *is* the ground truth of what executed.

**Why A.** The command string is the exact thing the `GuardedRunner` executed, so assets
derived from it faithfully describe what the loop actually touched. Robustness (loops, pipes,
multiple URLs, quoting) is handled by extracting *all* URLs and using `shlex` for flag
parsing, and is **evaluated by unit tests** over representative command shapes (curl, `-X POST`,
a `for`-loop over ids, an out-of-scope URL) rather than a performance benchmark — the options
differ on extraction *correctness*, which tests measure directly, not on anything timed. Edge
cases that don't parse yield **zero** assets (never a wrong/duplicate one): extraction failure
degrades to "no asset," never to a bad record.

**Anchoring choice.** Anchor the produced fact to the **endpoint** asset(s) the probe touched
(the finest-grained, most useful unit for coverage). Service/host/domain are still registered
(so the world model is complete and dedup works) but coverage is measured at endpoint
granularity, matching ARTEX's `(url, method)` dedup key.

### Decision 2 — Coverage denominator: discovered assets (chosen), not a seeded scope inventory

ARTEX's coverage is `tested / in-scope-assets`. In ARTEX the denominator comes from scope
*rules* that enumerate expected assets; ARES has no such enumerated inventory for a black-box
web target — only the allowlist (a gate, not a list of endpoints).

- **Option A — discovered-only denominator (CHOSEN):** `tested = assets with ≥1 anchored
  fact`, `total = assets registered so far`, `by_type`. Coverage answers *"of what I've found,
  how much have I actually reasoned about?"* Honest with no oracle, and it rises as the agent
  both discovers and tests.
- **Option B — seed the denominator from an expected-asset list.** Rejected for v1: we have no
  trustworthy seed for a black-box target, and inventing one would (a) leak the attack surface
  (the very spoon-feeding we are removing) and (b) make coverage a target to game. If a lab
  ever ships an expected-asset manifest, this helper can take an optional denominator later
  without changing its callers.

Coverage is surfaced as a **floor, not a goal** (ARTEX §1.4): the digest labels it as progress
and keeps the "depth over breadth" framing, so the agent does not sweep shallowly to pad it.

### Decision 3 — Record asset failures silently; never let extraction break a run

Asset extraction/registration is best-effort working memory. A malformed URL, a
`validate_asset` rejection, or any extractor error MUST be swallowed (the probe's fact is still
recorded, the loop continues). Rationale: the asset layer is an aid, not a correctness
dependency; a bug in extraction must never fail an otherwise-good run or lose a finding.

## Risks / Trade-offs

- **Noisy/partial extraction** (agent uses an odd command shape) → degrades to fewer/no assets,
  never wrong ones; covered by extractor unit tests over varied shapes.
- **Coverage misread as a goal** → mitigated by the "floor, not goal" digest wording (Decision
  2) and by not exposing internal scores.
- **Write volume** (an extra upsert + anchor per probe) → negligible at SQLite scale and single
  run; writes are serialized on the existing connection, same as fact recording.
- **Over-counting services/hosts in `total`** could depress coverage → mitigated by measuring
  coverage at **endpoint** granularity (Decision 1 anchoring), with service/host/domain present
  for completeness but reported per-type so the numbers stay legible.

## Migration Plan

Purely additive: no schema migration (tables already exist), no API breakage, no dependency.
Rollback = revert the change; existing runs simply go back to empty asset/anchor tables. The PR
stays **draft** until the companion ADR is `accepted` and a teammate reviews (AGENTS.md §5).

## Open Questions

- Should SSRF probes (which touch an *internal* URL via the target) anchor to the **internal**
  host as a distinct asset, or to the target endpoint that triggered the fetch? Deferrable: it
  does not change this change's specs, approach, or tasks (SSRF asset modelling is a later
  capability); v1 IDOR anchors to the endpoint the command requested.
