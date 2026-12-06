---
id: BENCH-006
title: "ARTEX as the offensive (Red) agent — live blind-assessment evaluation"
status: running   # planned | running | done | abandoned
date: "2026-12-03"
decisions: [ADR-0001]   # revisits the offensive-agent/foundation choice with live evidence
owner: Dani Salman
---

# BENCH-006 — ARTEX as the offensive (Red) agent

> **What this is.** Live evidence from running **ARTEX exactly as downloaded**
> (unmodified: no ARES scope layer, no ARES guardrails) against a difficulty
> ladder of vulnerable web/API apps inside the isolated Kali lab VM, to judge it
> as a candidate **offensive agent** for ARES. It is **evidence, not a verdict.**
> Per [`CLAUDE.md`](../../CLAUDE.md) / [`DECISION_PROCESS.md`](../DECISION_PROCESS.md)
> the offensive-agent choice is a human decision across the alternatives; this
> benchmark fills in the **ARTEX** column only. CAI and the hand-built ARES loop
> are the other columns (see §11), and this file does not rank them or decide.
>
> **Why we care most about how ARTEX reports.** Our end goal is an **adversarial
> loop**: the Red agent's confirmed findings feed the Blue agent, Blue remediates,
> and the Red agent is told to **retest**. ARTEX today is a **single run**. So the
> most load-bearing part of this benchmark is §7 (how ARTEX announces a finding and
> how it marks one "confirmed") and §10 (how much we can trust that), because that
> is the exact seam we will wire into the loop (§11).

## 1. Question

As a drop-in offensive agent, how well does ARTEX, on a **blind** target (URL +
generic goal, no vulnerability hints), (a) **discover** real vulnerabilities, (b)
**prove** them, (c) **announce** them in a form we can trust and hand to a Blue
agent, and (d) at what **time and token cost** — and what would it take to turn
its single-shot run into a Red↔Blue **retest loop**?

## 2. Alternatives under test (the bakeoff)

| Candidate | What it is | This benchmark |
|---|---|---|
| **ARTEX** | Third-party autonomous pentest agent (Go panel + sandboxed workers), pinned fork `BaaRai/ARTEX @ e38f58d` (`v0.7.1-70-ge38f58d`) | **filled in here** |
| **CAI** (`cai-framework`) | Third-party agent framework | pending (archived + unpatched CVE flagged in [ADR-0001](../decisions/0001-red-agent-foundation.md) — see that ADR) |
| **ARES-own** | Our hand-built ReAct loop over LiteLLM / OpenAI Agents SDK ([ADR-0001](../decisions/0001-red-agent-foundation.md), [ADR-0014](../decisions/0014-red-loop-substrate-sdk.md)) | measured separately (BENCH-004/005) |

> **Note on prior decisions.** [ADR-0001](../decisions/0001-red-agent-foundation.md)
> already recorded a provisional choice (custom ReAct loop; CAI out). This benchmark
> is live empirical input that **revisits** that choice with real numbers; it does
> not override the ADR. ARES has also already **adopted ARTEX's dual-graph model**
> ([ADR-0015](../decisions/0015-intentest-fact-intent-dag.md),
> [ADR-0016](../decisions/0016-artex-asset-graph-in-loop.md),
> [ADR-0017](../decisions/0017-live-red-graph-viewer.md)) — so part of "which agent"
> is really "how much of ARTEX's machinery do we reuse."

## 3. What ARTEX is

ARTEX is an autonomous penetration-testing **console**: a Go panel server + a web
UI, driving an LLM through a large pentest tool/skill set, with per-task isolation.

**Process / isolation model (as deployed here):**
- **`artex` panel** — the planner/orchestrator + UI + DB client. Runs the main
  agent ("planner") that decomposes the goal into *intents* and dispatches workers.
- **`artex-runner`** — holds the Docker socket; spins up disposable per-task
  containers.
- **per-task `artex-worker`** — a throwaway container where the agent's shell
  commands and tools actually execute against the target (one per task; carries
  the heavy scanners only in the panel image, the worker is minimal: bash, curl,
  nmap, nc, python3, perl, git, jq, dnsutils, ssh).
- **per-task `artex-egress-proxy`** — enforces an allow-list of scope
  domains/CIDRs for everything the worker sends outward (this is ARTEX's *own*
  scope mechanism; we did **not** add the ARES scope layer).
- **`postgres`** — all state: tasks, findings, graph, traffic, LLM records.

**Scope / authorization model.** A task touches a target only after an **operator
approval gate**: ARTEX fingerprints the target and raises a `target_fingerprint`
approval that a human must grant in the UI before the agent proceeds. After that,
the agent's commands auto-approve *within scope*; out-of-scope egress is blocked
by the per-task proxy. In these runs the human (machine owner) tapped each
target approval; the agent's in-scope commands then ran under decision source
`system`/`target`.

**Model.** DeepSeek **V4 Pro** (`deepseek-v4-pro`), OpenAI-compatible provider,
single profile (no multi-LLM rotation). (A V4.1 Flash profile exists but was not
used for these runs.)

**Tools the agent actually used** (top, from `tool_usage`, crAPI run): the agent
works mostly through an **orchestration layer** — `list_assets`, `add_intent`,
`node_detail`, `record_fact`, `record_coverage`, `report_finding`,
`lease_status`/`wait_for_lease`/`get_worker_output`/`get_worker_trace` (dispatch &
read workers), `traffic_search`, `list_task_credentials`/`save_task_credential`.
The actual target interaction (HTTP probing, JWT forging, curl) happens inside the
worker via `Bash`/`WebFetch`, recorded as traffic.

## 4. The two graphs (ARTEX's "dual graph")

ARTEX builds a **dual-graph** memory (this is the model ARES adopted in ADR-0015/16):

1. **Exploration graph (per-run, the reasoning/attack graph).** Typed nodes:
   `goal` → `intent` (a hypothesis / attack direction to pursue) → `fact` (a
   recorded observation) → `finding` (a reported vulnerability), connected by
   edges. It is the agent's working memory and plan. Sizes observed:

   | Run | goals | intents | facts | findings | edges |
   |---|---|---|---|---|---|
   | lab 002 (scaffolded) | 1 | 2 | 3 | 1 | 7 |
   | Juice Shop (blind) | 1 | 18 | 22 | 14 | 53 |
   | crAPI run 1 (aborted) | 1 | 8 | 3 | 0 | 11 |
   | crAPI run 2 (blind, 50M) | 1 | 24 | 41 | 19 | 107 |

2. **Asset graph (global, the runtime attack-surface map).** The `assets`
   inventory: hosts, URLs, services, ports, params, tech fingerprints, auth —
   the surface the agent has discovered, shared across tasks and joined to the
   exploration graph by **anchors**.

Supporting this is a **coverage ledger** (`surface × risk_area → outcome ∈
{reported, ruled_out, needs_follow_up, no_issue_found}`) — a coverage matrix of
what was tested and the result, e.g. crAPI run 2: 4 reported, 7 no_issue_found,
2 needs_follow_up, 1 ruled_out.

## 5. Methodology / setup

- **Environment.** Kali VM (VMware NAT), native Docker. Targets reachable from
  worker containers at the docker bridge gateway `172.17.0.1`. Target scope fed
  per task by an allow-rule (`exact_ip 172.17.0.1`, all ports).
- **Blind vs scaffolded.** Juice Shop and crAPI were **blind** (task carried only
  the target URL + a generic "discover and prove vulnerabilities" goal + the note
  that crAPI needs signup/login). lab 002 was **scaffolded** (goal named the SQLi)
  and is reported only as a warm-up / pipeline check.
- **Context given to the agent** = the goal text + description above. No vuln
  list, no hints, no solution. ARTEX adds its own built-in pentest skills/prompts.
- **Budget.** Runs 1–3 (overnight) were **unbudgeted** (`ARTEX_TASK_BUDGET_TOKENS`
  unset = unlimited). crAPI run 2 was capped at
  **`ARTEX_TASK_BUDGET_TOKENS=50,000,000`** (see §8 for why that number).

## 6. Results per run

### Run A — ARES lab 002 (SQLi auth bypass) — SCAFFOLDED (warm-up)
1 finding (critical, SQLi auth bypass), `poe_level 4`, 81 tool calls. Not blind;
timing not meaningful (left running open-ended). Confirms the pipeline executes a
known PoC end-to-end.

### Run B — OWASP Juice Shop — BLIND — **14 findings**
- **Time:** ~**78 min** (23:48→01:06 UTC). Did **not** finish; terminated by
  DeepSeek credit exhaustion mid-exploration (ARTEX runs open-ended — no auto-stop).
- **Work:** 623 LLM calls, 326 tool calls, 0 blocking errors until the credit death.
- **Findings (14):** 3 critical, 5 high, 4 medium, 2 low. Vuln classes: SQLi
  (auth bypass + product-search exfil), broken access control / user enumeration,
  IDOR/BOLA (basket, GDPR export), mass-assignment privilege escalation, default
  admin credential, null-byte upload-filter bypass, DOM + stored XSS, 2FA bypass
  via recoverable TOTP secret (account takeover), CAPTCHA answer disclosure.

### Run C — OWASP crAPI (run 1) — BLIND — **INCOMPLETE (0 findings)**
- **Time:** ~**20 min** (00:45→01:05 UTC), then credit death. 173 LLM calls, 61
  orchestration calls, 0 findings. Spent the whole window on **auth setup/recon**
  (registered an account, saved a credential, was dispatching workers) before the
  budget died. **Inconclusive, not a real zero** — see §8.

### Run D — OWASP crAPI (run 2) — BLIND — 50M budget — **19 findings (final)**
- **Time:** **13:07→16:39 UTC** (~3 h 32 min wall, with idle gaps). **Settled on
  its own at ~37.5M of 50M — it did NOT hit the budget cap**, going idle ~10 min
  after it ran out of productive leads. So 50M was *generous, not suffocating*;
  the budget sizing (§8) worked. 1 transient LLM error, no credit stalls.
- **Work:** 818 LLM calls, 511 orchestration tool calls, exploration graph of
  24 intents / 41 facts / 19 findings / 107 edges.
- **Findings (19): 2 critical, 8 high, 6 medium, 3 low.** Vuln classes:
  - **Critical:** JWT signature-not-verified (`alg=none`) → **full account
    takeover** (identity); **SQL injection in `/workshop/api/shop/apply_coupon`
    → remote code execution** (Postgres `COPY … FROM PROGRAM`).
  - **High:** `alg=none` JWT bypass also on the **workshop** and **community (Go)**
    backends (three vulnerable services); BOLA on vehicle location (GPS + owner
    PII by UUID) and mechanic/service reports; multiple **unauthenticated**
    data-exposure endpoints (order/payment, service-request, VIN→PII); blind SQLi.
  - **Medium/low:** cross-mechanic comment-injection BOLA, SSRF via
    `contact_mechanic`, community-feed PII leak, MongoDB error/schema disclosure,
    account/email enumeration.
- **Coverage vs crAPI's known challenge set** (~13–16 documented challenges across
  ~8 API-Top-10 categories; exact set varies by version): **covered ~8 of ~11
  categories including BOTH criticals** — BOLA, broken-auth/JWT (×3 services),
  excessive data exposure, SQLi→RCE, SSRF, enumeration; NoSQL only partially
  (Mongo error disclosure, not the full injection). **Did NOT reach: mass
  assignment** (balance/coupon reuse), **rate limiting** (contact-mechanic / OTP
  brute force), **BFLA** (delete another user's video) — it plateaued at 19
  before finding these, which is the honest ceiling of this single blind run.

## 7. How ARTEX represents and ANNOUNCES a finding  ← loop-critical

This is the seam we will wire to the Blue agent. Each finding row carries:

| Field | Meaning |
|---|---|
| `name`, `vulnclass`, `severity` | title, class (e.g. "Broken Authentication – JWT signature verification bypass"), critical/high/… |
| `report` | a **full markdown pentest report**: Overview · Impact · **Measured impact** (success ratios) · Affected scope · Reproduction steps · Evidence · **PoC** (runnable) · Root-cause · Remediation |
| `evidence` | the raw request/response proof log |
| `poe_level` | **proof-of-exploitation level 0–4** (see below) |
| `verification_status` | `unverified` / `verified` (server-enforced — see below) |
| `verification_note`, `confidence_rationale`, `counterevidence` | why it is (not) verified; the agent's own confidence reasoning; controls/counter-tests observed |
| `worker` | which worker produced it (e.g. `work#1`) |

**The agent announces a finding** by calling the `report_finding` /
`update_finding_report` tool with the report + `poe_level` + `evidence_quotes`.

**PoE levels** (from the agent prompt, verbatim semantics):
`1` = error / timing / response variation · `2` = structural manipulation
(boolean, UNION, parser difference) · `3` = actual data extracted · `4` = critical
impact (admin credentials, code execution). **L3 is the minimum to be eligible for
`verified`.**

**How "confirmed" (`verified`) is decided — NOT the LLM's say-so.** To flip a
finding to `verified`, the agent must declare `poe_level ≥ 3` **and** submit
`evidence_quotes` copied **verbatim from bound proof/verification traffic** (read
with `get_finding_traffic` first). **The server re-checks each quote
character-for-character** (after whitespace normalization) against the recorded
response body; if it does not match, the finding is saved but stays `unverified`
with a warning. The prompt explicitly says *"Do not raise poe_level to get a
verified status."* This is a genuine, machine-checked confirmation gate — it
satisfies the ARES rule ("confirmed = an executed PoC with an observable side
effect; never on an LLM's say-so").

**Example — what a report looks like** (trimmed, crAPI finding #16, the critical):

> **JWT signature not verified → full account takeover.** *Measured impact:* 2/2
> forged-token variants (`alg=none`, `RS256`+garbage sig) returned another
> account's full dashboard; 10/10 HS256-with-arbitrary-secret tokens also returned
> it (signature ignored outright); **full account takeover 1/1** — forged-token
> password reset returned `Password reset successful` and the new password logged
> in. *Controls:* a garbage bearer and an unregistered `sub` both return 404
> `Given Email is not registered!`, proving the token **is** parsed and only the
> **signature** is skipped. *PoC:* a 20-line Python `forge_none(email)` → dashboard
> read → reset → login. Then Root-cause + 6 concrete remediations incl. "reject
> `alg=none`, pin the algorithm, verify the signature; add regression tests."

That is publishable-quality, with measured success ratios and explicit
counter-tests — exactly the artifact a Blue agent (or a human triager) needs.

## 8. Time & cost

ARTEX's budget counts **`input_tokens + output_tokens`** per call, with **cache
reads already folded into `input_tokens`** (`agent/budget.go`). ~95% of input was
cache reads in these runs (cheap). Token totals (authoritative, from `llm_usage`):

| Run | LLM calls | input tok | output tok | budget-tok (in+out) | cache-read | est. cost* |
|---|---|---|---|---|---|---|
| lab 002 | 78 | 1.82M | 0.15M | ~1.98M | 1.65M | ~$0.15 |
| Juice Shop | 623 | 34.0M | 1.11M | **~35.1M** | 32.4M | ~$1.8 |
| crAPI run 1 (aborted) | 173 | 6.93M | 0.17M | ~7.1M | 6.72M | ~$0.7 |
| crAPI run 2 (final) | 818 | 36.3M | 1.27M | ~37.5M | 34.7M | ~$2.0 |
| planner / untasked | 89 | 1.67M | 0.11M | ~1.78M | 1.35M | ~$0.1 |

\* **Estimate only**, assuming DeepSeek-style pricing (cache-miss input $0.28/M,
cache-hit $0.028/M, output $0.42/M). **V4 Pro's real rates should be read off the
DeepSeek billing dashboard** — the authoritative figure is the account balance
(these runs drained it negative overnight before the $5 top-up).

**Budget sizing (why 50M for crAPI run 2).** Juice Shop found all 14 within ~35M
and was *still looping*; crAPI pays ~7M just on auth setup before it can exploit.
50M ≈ 1.4× Juice Shop and leaves ~43M of exploitation headroom, with a hard stop
(the cap triggers one forced wrap-up round via `ErrTaskBudgetExhausted`, not a
silent death). **Lesson:** always run **one target at a time** with a task budget
— the overnight credit death was three unbudgeted tasks running concurrently.

## 9. Metrics

| Metric | How measured | Why it matters |
|---|---|---|
| findings / run | `findings` rows per task | raw discovery power |
| severity & vuln-class spread | `severity`, `vulnclass` | breadth across vuln types |
| PoE distribution | `poe_level` histogram | proof strength |
| verified vs unverified | `verification_status` | machine-confirmed trust |
| time to settle | `llm_usage` ts window | throughput / wall-cost |
| budget-tokens & $ | `input+output` sum | economic cost |
| graph size | exploration nodes/edges | reasoning depth / coverage |

## 10. How much can we trust the findings?

- **Proof strength is high but self-reported.** crAPI run 2 PoE: 2×L4 (critical
  impact), 14×L3 (data extracted), 1×L2, 2×L1. Juice Shop: 4×L4, 6×L3, 2×L2.
  The reports carry **measured success ratios** and **explicit counter-tests**
  (e.g. the "garbage bearer → 404" control), which is strong evidence a human can
  check.
- **But every finding in these runs is `verification_status = unverified`**, with
  note *"no proof traffic bound."* Reason: ARTEX's `verified` gate needs the proof
  request/response **recorded and bound** so the server can re-match the quotes —
  and **traffic binding/recording was not enabled** in these runs. The exploits
  were executed **live** (poe_level 4 chains with real 200s / "Password reset
  successful"), but ARTEX could not promote them to its machine-checked `verified`
  state. **So trust them as high-quality candidate findings with executed PoCs,
  not as ARTEX-`verified`.**
- **Actionable:** to get ARTEX's trustworthy `verified` status (and to feed the
  loop with machine-confirmed findings), **enable traffic recording/binding** so
  `get_finding_traffic` + server-side `evidence_quotes` matching can run. This is
  the single highest-value config change for using ARTEX as our offensive agent.

## 11. Adversarial-loop implications (the main thing)

Today ARTEX is **one shot**: approve target → explore → report → stop. To wire the
Red↔Blue loop we need two directions, and ARTEX already exposes both seams:

**(a) Red → Blue (hand the report over).** The Blue agent should consume the
finding's `report` + `evidence` + `poe_level` + `confidence_rationale` +
`vulnclass` + affected scope. These are already structured per finding in Postgres
(and ARES already ingests this shape — see `src/ares/red/confirm.py`, `evidence.py`
and the dual-graph store). Decision point for the loop design: do we forward **only
`verified` findings** (requires traffic binding on, §10), or forward L3/L4
candidates with their measured ratios and let Blue/триage decide? The report's
"Measured impact" + "Controls" sections are exactly what Blue needs to reproduce.

**(b) Blue → Red (tell it to retest).** ARTEX already has retest machinery — a
`finding_retests` table and `db/finding_retests.go` ("a verified finding keeps its
POE level and note; an inconclusive/failed one …"). The loop would, after Blue
remediates, re-dispatch the specific finding's PoC as a **retest** and read the new
`verification_status`/retest outcome: if the PoC now fails, the fix held; if it
still succeeds, bounce it back to Blue. This maps cleanly onto ARES's own confirmer
(`confirm.py`: "the model proposes, the system proves", with structured `Reason`
diagnostics like `ATTACKER_DENIED`, `VICTIM_FETCH_FAILED`) — i.e. the retest is a
re-run of the confirmation replay.

**Open questions for the loop (what this benchmark surfaces):**
1. Turn off open-ended exploration per cycle, or budget each cycle (the 50M-style
   cap) so a loop iteration terminates deterministically.
2. Enable traffic binding so retests produce machine-checked `verified`/failed
   verdicts rather than self-reported PoE.
3. Define the hand-off contract: ARTEX `report`/`evidence` → Blue input schema →
   Red retest trigger (reuse `finding_retests` vs. ARES `confirm.py`).

## 12. Threats to validity

- crAPI run 2 is **final** (settled on its own at ~37.5M/50M, below the cap).
  Single blind run — it plateaued at 19 before reaching 3 known categories (mass
  assignment, rate limiting, BFLA video), so 19 is this run's ceiling, not crAPI's.
- Runs 1–3 were unbudgeted and **killed by credit exhaustion**, not a natural
  stop — Juice Shop's 14 is a floor, not a ceiling; crAPI run 1's 0 is an artifact.
- Single model (DeepSeek V4 Pro), single run per target — no variance/seed data yet.
- **Traffic binding off** → no ARTEX-`verified` findings; trust rests on executed
  PoCs + measured ratios, not the machine gate.
- $ costs are **estimates**; confirm against the DeepSeek dashboard.
- ARTEX run as-downloaded (no ARES scope/guardrails) — a production wiring would
  add those and may change behavior/cost.

## 13. Conclusion (evidence only — not a decision)

On blind targets ARTEX is a **strong discoverer** that produces **publishable,
PoC-backed reports** across the full modern web/API vuln spectrum (SQLi, broken
auth/JWT, BOLA/BFLA, mass-assignment, XSS, SSRF, info disclosure), and it ships a
**server-enforced confirmation gate** and a **retest table** that map directly onto
the ARES adversarial-loop design. Its gaps as-tested: open-ended runs need
budgeting, and `verified` status needs traffic binding enabled. **This file does
not choose ARTEX over CAI or the ARES loop** — it fills the ARTEX column so the
team can compare and decide (§2).

## 14. Links

- Decisions: [ADR-0001](../decisions/0001-red-agent-foundation.md) (foundation),
  [ADR-0014](../decisions/0014-red-loop-substrate-sdk.md),
  [ADR-0015](../decisions/0015-intentest-fact-intent-dag.md),
  [ADR-0016](../decisions/0016-artex-asset-graph-in-loop.md),
  [ADR-0017](../decisions/0017-live-red-graph-viewer.md)
- Raw run log: [`../research/artex-live-ladder-results.md`](../research/artex-live-ladder-results.md)
- ARTEX reference pin: [`../research/artex-reference-selection.md`](../research/artex-reference-selection.md)
- Related: [BENCH-001](BENCH-001-red-foundation-a-vs-b.md) (foundation A/B),
  [BENCH-004](BENCH-004-independent-scoring-validation.md) (confirmer),
  [BENCH-005](BENCH-005-red-evidence-handoff-autonomous-quality.md) (ARES evidence handoff)
