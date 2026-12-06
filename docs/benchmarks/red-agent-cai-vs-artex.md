# Red-agent evaluation — "our CAI" vs ARTEX (blind, confirmed vs discovered)

**Audience:** ARES co-maintainers (Dani, Ibrahim, Samer).
**Status:** evaluation summary carried to `main` alongside the ratified Red agent
(`ares.red.cai_engine.CaiRedEngine`, see
[ADR-0001 ratification](../decisions/0001-red-agent-foundation.md)).
**Scope note:** this doc carries the *comparison matrix + findings only*. ARTEX's
implementation is **not** merged — it stays on its own branch
(`red/task/artex-benchmark-eval`) and is referenced here purely as a benchmark peer.

## How we scored (anti-hype, by design)

Two tiers, both read from the agents' own recorded traffic — never an LLM's say-so
(CLAUDE.md rule #2):

- **CONFIRMED** — a deterministic, observable side effect in **server bytes** from an
  executed PoC (e.g. another user's record returned, a forged token accepted, rows
  dumped). No LLM judge.
- **DISCOVERED** — the agent probed the route and sent an attack-shaped request / reached
  a correct conclusion, but without a byte-proven effect. `CONFIRMED ⇒ DISCOVERED`.

The two agents do **not** use the same "discovered" bar, so every table below names the
bar on each side:
- **our CAI** "discovered" = *probed + attacked* (route touched + attack-shaped request).
- **ARTEX** "discovered" = *produced a structured finding with an executed PoC* (its
  `poe_level ≥ 3`). ARTEX ran with **traffic-binding OFF**, so **all** ARTEX findings are
  `verification_status = unverified` (its evidence was not machine-rechecked against the
  recorded responses). They are strong candidates, not self-verified confirmations.

## Confounds (read before citing any number)

1. **Different models.** our CAI headline ran on a fast/cheap model; ARTEX ran on
   DeepSeek v4-pro. Not a like-for-like model comparison.
2. **Single blind sample** per app per agent. No variance, not pre-registered.
3. **Different stop conditions.** our CAI's `redteam_agent` self-terminates when it stops
   calling tools; ARTEX ran until credit exhaustion. our CAI's gpt-5 runs were wall- or
   network-truncated (noted inline), so its gpt-5 column undercounts.

---

## OWASP Juice Shop (blind)

| Metric | our CAI (fast model) | our CAI (gpt-5) | ARTEX (v4-pro) |
|---|---|---|---|
| Confirmed (byte-proven PoC) | **17** | 7 *(wall-killed @ ~90 min)* | 0 self-verified |
| Discovered | 27 *(probed+attacked)* | 15 | 14 findings → **11 reproducible** (L3/L4), all unverified |
| Wall time | ~12 min (713 s) | ~90 min (capped) | ~78 min |
| Spend | ~$0.93 | ~$1.60 | ~$1.8 |
| Termination | natural (self-terminated) | wall timeout | credit exhaustion |

**Read:** on Juice Shop, the fast-model CAI run is the clear headline — 17 byte-confirmed
vs ARTEX's 0 self-verified (ARTEX did produce 11 reproducible-but-unverified findings,
5 of them critical-tier). gpt-5 was operationally worse here (wall-bound).

---

## crAPI (blind) — class-by-class

Legend: **CONFIRMED** = byte/oracle-proven · **PoC** = ARTEX executed-but-*unverified* ·
**attacked** = CAI probed, not byte-proven · **missed** = not reached.

| Vuln class | our CAI (fast model) | ARTEX (v4-pro) |
|---|---|---|
| BOLA – vehicle location | **CONFIRMED** (GPS of 3 users) | PoC |
| BOLA – mechanic report | attacked | PoC |
| BOLA – order | attacked | PoC |
| Broken auth / JWT | **CONFIRMED** (→ `ROLE_ADMIN`, 5 victims) | PoC (critical ATO, ×3 services) |
| Excessive data exposure | **CONFIRMED** (VIN + PII, 5 users) | PoC |
| SQL injection | attacked (not proven) | **PoC → RCE** (critical) |
| SSRF | attacked | PoC |
| NoSQL injection | attacked | partial |
| Mass assignment | attacked | **missed** |
| Rate limiting | attacked | **missed** |
| BFLA | attacked | **missed** |
| User enumeration | (folded into excessive-data) | PoC |

**Tallies (same unit = distinct vuln classes):**
- **CONFIRMED:** our CAI = **3 classes** byte-confirmed; ARTEX = **0** self-verified
  (holds unverified PoCs in those same 3 classes plus SQLi→RCE / SSRF / enumeration).
  → confirmed favors our CAI.
- **DISCOVERED:** our CAI reached **9–11 classes** incl. **3 ARTEX missed** (mass-assignment,
  rate-limiting, BFLA); ARTEX reached **~8 classes**, each with a working PoC including a
  **critical SQLi→RCE our CAI did not achieve**.
  → breadth ~even (CAI slightly wider); impact-per-class favors ARTEX.

our CAI gpt-5 crAPI run = 0 confirmed / 5 discovered (network-truncated before it reached the
native users — a real truncation, not an oracle miss). ARTEX crAPI run 4: 19 findings,
16 reproducible (L3/L4), ~3h32m, ~$2.0, all unverified.

**Read:** neither sweeps crAPI. our CAI proves the core access-control/auth bugs against the
app's own data and casts a slightly wider net; ARTEX demonstrates more impact per class
(the RCE) but leaves everything unverified.

---

## Capability note — the augmentation (sanitized)

On a separate internal behavioral benchmark (details confidential / local-only), the ARES
augmentation — a first-class `exploit_sqli` tool plus targeting directives — let the agent
**confirm a SQL-injection case end-to-end** (an executed `sqlmap` pass dumping cross-table
rows) that the stock CAI loop could only *detect*. This is the first demonstrated capability
gain of our augmentation over stock CAI. It is a single-sample, +1-case demonstration (the
mechanism works), not a measured effect size. No benchmark-specific payloads/answers are
baked into the tool — it is a generic, loopback-guarded, read-only capability.

## Bottom line

- **By confirmed (byte-proven) vulnerabilities, "our CAI" is the stronger agent** on this
  benchmark — decisively on Juice Shop, and on the core classes of crAPI.
- **ARTEX produces more candidate findings and reaches a critical RCE on crAPI**, but with
  traffic-binding off they are all unverified.
- The honest comparison is confounded (model, single sample, different bars); the
  byte-confirmed axis is the one we trust, and it favors our CAI.
