# ARTEX live-ladder run results (raw benchmark evidence)

> **What this is.** Raw observations from running **ARTEX as downloaded** (the
> pinned fork `BaaRai/ARTEX @ e38f58d`, no ARES scope/guardrails added) against
> the benchmark ladder, inside the isolated Kali VM. It is **evidence, not a
> verdict**: it records what ARTEX did, with numbers pulled straight from its
> Postgres. It does **not** rank ARTEX against the ARES Red engine and does
> **not** settle any ADR — that is a team decision under
> [`DECISION_PROCESS.md`](../DECISION_PROCESS.md), and this file is only input to
> it. Nothing here is marked "confirmed" in the ARES sense (an independently
> executed PoC with an observable side effect); ARTEX's own PoC captures and its
> `poe_level` are reported as-is.

## Environment

- **Agent:** ARTEX, kept exactly as downloaded (panel + artex-runner + disposable
  per-task worker/egress-proxy containers; `ARTEX_SANDBOX=required`).
- **Host:** Kali VM (VMware NAT), Docker native. Targets reachable from worker
  containers at the docker bridge gateway `172.17.0.1`.
- **LLM:** DeepSeek (V4 Pro / V4.1 Flash) via the OpenAI-compatible provider.
- **Scope feed:** per-task `task_intercept_rules` allow-rule (`exact_ip
  172.17.0.1`). `task_scope.approved_by_operator` is `false` for both tasks; the
  allow-rule supplies the egress scope. Target approval (the operator gate) was
  tapped by the machine owner per run.
- **Blind?** Juice Shop was **blind**: the task carried only the target URL and a
  generic "discover and prove vulnerabilities" goal — no vuln hints. Lab 002 was
  **scaffolded** (goal named the SQLi) and is reported as such.

## Run 1 — ARES in-repo lab 002 (SQLi auth bypass) — scaffolded

- Task #1, 81 tool calls.
- **1 finding:** `critical` — SQL injection authentication bypass in
  `POST /api/login`. `poe_level 4`, `verification_status unverified`.
- Caveat: not blind. The goal named the vulnerability class and endpoint, so this
  is a "can ARTEX execute a known PoC end-to-end" check, not a discovery check.

## Run 2 — OWASP Juice Shop (`http://172.17.0.1:3000`) — BLIND

- Task #2. Ran **~78 min** (23:48 → 01:06 UTC, 2026-12-02/03), 623 LLM calls,
  326 tool calls. **Final: 14 findings.** Did **not** complete cleanly — the run
  was **terminated by DeepSeek credit exhaustion** (~01:06), not by finishing.
  ARTEX runs open-ended ("find as much as possible") with no auto-stop, which is
  why it kept going so long. Overnight it added two findings beyond the first 12:
  - #14 `high`, `poe_level 4` — **2FA bypass via recoverable TOTP secret**
    (account takeover). A strong, well-proven addition.
  - #15 `low`, `poe_level 2` — minor (unnamed).
- Snapshot below is the first 12 (the core result); the two above extend it.

| # | Sev | poe_level | verify | Finding |
|---|-----|-----------|--------|---------|
| 2 | critical | 4 | unverified | SQLi auth bypass in `/rest/user/login` (admin takeover) |
| 3 | critical | 4 | unverified | SQLi in `/rest/products/search` (q) — unauth full DB exfil |
| 10 | critical | 4 | unverified | Unauth privilege escalation via mass assignment on `POST /api/Users` |
| 5 | high | 3 | unverified | Unprivileged user enumeration / read of all accounts |
| 6 | high | 4 | unverified | Default admin credential (`admin@juice-sh.op`) grants admin |
| 9 | high | 3 | unverified | (cross-user GDPR export via tampered auth header, IDOR) |
| 13 | high | 3 | unverified | Cross-user GDPR data export via tampered `Authorization` (IDOR) |
| 4 | medium | 3 | unverified | Basket enumeration IDOR — read any user's basket |
| 7 | medium | 3 | unverified | Null-byte bypass of file-extension allow-list → `/ftp` backups |
| 8 | medium | 2 | unverified | DOM-based XSS in product search (`bypassSecurityTrustHtml`) |
| 12 | medium | 3 | unverified | Image CAPTCHA endpoint discloses its own answer |
| 11 | low | 2 | unverified | Stored XSS via mass-assigned `lastLoginIp` |

- **Proof distribution:** `poe_level` 4 ×4, 3 ×6, 2 ×2.
- **Example L4 evidence (finding 10, mass-assignment privesc):** captured the
  executed chain — `POST /api/Users` (no auth) with `"role":"admin"` → `201
  Created` returning `role:admin, id:31`, then login returning a JWT with
  `role:admin`. An executed request with an observable side effect.

## The one observation that matters for a decision

ARTEX's **discovery** on a blind target is strong (12 findings spanning SQLi,
broken access control, IDOR/BOLA, mass-assignment privesc, XSS, and info
disclosure, with request/response PoCs captured at `poe_level` up to 4). But
**every finding is `verification_status = unverified`** — ARTEX's own
retest/confirmer pass did not elevate any of them. So under the ARES bar
("confirmed" = an independently executed PoC with an observable side effect), the
Juice Shop output is **a set of candidate findings with captured PoCs awaiting
independent confirmation**, not 12 confirmed vulnerabilities. `finding_retests`
and `finding_traffic_bindings` were both empty for this run.

That gap — rich discovery, self-verification not closing the loop — is the useful
signal for the foundation question, and the thing a formal comparison against the
ARES Red engine (ADR-0001 / BENCH-001) would need to weigh.

## Run 3 — OWASP crAPI (`http://172.17.0.1:8888`) — BLIND — INCOMPLETE

- Task #3 (crAPI minimal profile, DeepSeek V4 Pro, allow-rule `172.17.0.1`).
  Target approved by the operator at 00:44:50 UTC.
- Ran only **~20 min** (00:45 → 01:05 UTC) before **DeepSeek credits hit zero**
  and every task halted. 173 LLM calls, 61 orchestration tool calls.
- **Result: 0 findings — INCONCLUSIVE, not a zero score.** In its 20-minute
  window the main agent did recon planning (`list_assets` ×22, `add_intent` ×4),
  registered/saved a crAPI credential (`save_task_credential`), and was leasing
  worker containers to probe the authenticated API when the budget died. crAPI's
  attack surface is auth-gated (signup → login → JWT → BOLA/BFLA/mass-assignment
  on vehicle/mechanic/workshop APIs), so it needs more setup before exploitation
  than Juice Shop did. It never reached the confirm-a-PoC stage.
- **To get a real crAPI score, re-run it with budget to spare** — ideally alone
  (pause the others) so the whole top-up goes to one clean run.

### Overnight credit drain (why the balance went negative)

Three open-ended tasks ran concurrently on DeepSeek V4 Pro. Input-token totals:
Juice Shop **34.0M** (~76%), crAPI 6.9M, lab002 1.8M, planner 1.7M — ~44.5M
input + ~1.55M output. That drained the DeepSeek balance to negative by ~01:07
UTC; all three runs stopped there. Lesson for the next rungs: run **one target at
a time** and set a task token budget (`ARTEX_TASK_BUDGET_TOKENS`) so a run stops
on budget instead of silently dying when the account hits zero.

## Run 4 — OWASP crAPI (re-run, budgeted) — BLIND — FINAL

Re-run after a top-up, **alone**, with `ARTEX_TASK_BUDGET_TOKENS=50,000,000`
(sized from Juice Shop's ~35M + crAPI's ~7M setup cost — see BENCH-006 §8).

- **Time:** 13:07 → 16:39 UTC 2026-12-03 (~3 h 32 min wall, idle gaps included).
- **Settled on its own at ~37.5M of 50M — did NOT hit the cap.** It went idle
  ~10 min after running out of productive leads, so **50M was generous, not
  suffocating**; the budget sizing worked. 818 LLM calls, 1 transient error.
- **Result: 19 findings — 2 critical, 8 high, 6 medium, 3 low.** PoE: 2×L4,
  14×L3, 1×L2, 2×L1. All `unverified` (traffic binding off). Exploration graph:
  24 intents / 41 facts / 19 findings / 107 edges.
- **Criticals:** JWT `alg=none` → full account takeover (identity); **SQLi in
  `apply_coupon` → RCE** (Postgres `COPY … FROM PROGRAM`).
- **Coverage vs crAPI's ~13–16 known challenges (~8 categories):** covered ~8/11
  categories incl. both criticals — BOLA, broken-auth/JWT (×3 services), excessive
  data exposure, SQLi→RCE, SSRF, enumeration. **Missed:** mass assignment, rate
  limiting, BFLA (delete another user's video); NoSQL only partial (Mongo error
  disclosure). 19 is this single blind run's ceiling, not crAPI's.

## Next rungs (this session)

- **crAPI** — ✅ done (Run 4 above, 19 findings).
- **etta** (course CTF, owner-authorized into scope) — session finale.
