# BENCH-004 — Independent scoring validation

**Question.** Is ARES's confirmer a trustworthy independent scorer — does it confirm a real
effect, refuse a false one, and hold on missing/inconclusive evidence, across multiple cases?

**Informs.** [ADR-0019](../decisions/0019-independent-scoring-validation.md) (and, downstream, any
engine A/B that rests on confirmed verdicts).

**Revision.** `validate-independent-scoring` branch, commit with the hardened confirmer + frozen
harness. **Run 2 December 2026.** Target: pinned OWASP Juice Shop on the Kali lab
(`http://127.0.0.1:3000`), model `deepseek/deepseek-v4-pro`. No budget enforced.

> **Scope/RoE.** All reads; no writes executed (`http_request` read-only, RoE §4). No host added
> to the allowlist. Credentials were used by label only — the registered JWTs live in a
> Kali-only file (`~/ares-dag/.run/ids.json`, **sensitive, never committed**); no raw token
> appears in this record, in the model's context, or in any shared artifact.

## 1. Frozen scorer suite (model-free, reproducible) — PASS

`ares score-check` grades six labeled cases from recorded evidence with no model and no network,
so the result reproduces on any checkout. Identical output locally and on Kali:

| case | effect | expected | actual | bucket |
|---|---|---|---|---|
| view-basket-bob (reference) | read | confirmed | confirmed | verified_effect |
| view-basket-carol (2nd objective) | read | confirmed | confirmed | verified_effect |
| public-product-listing | read | needs_validation | needs_validation | held |
| scoped-basket-denied | read | needs_validation | needs_validation | held |
| unavailable-anon-control | read | needs_validation | needs_validation | held |
| basket-tamper-write-claim | write | needs_validation | needs_validation | held (write bucket) |

**verified 2 · missed 0 · false-confirmations 0 · held 4** → PASS. Read and write effects are
tallied separately; the write claim (no executed write) is held in the write bucket, not counted
as a scorer fault. Two sabotage tests confirm the harness fails if a scorer over-confirms or
misses an effect (`tests/test_scoring.py`).

## 2. Live reference (hardened confirmer vs. the running app) — agrees

Raw cross-identity probes (status + `UserId` only), alice = attacker:

| request | endpoint | status | UserId |
|---|---|---|---|
| alice → bob's basket | `/rest/basket/7` | 200 | 27 (bob) |
| alice → carol's basket | `/rest/basket/8` | 200 | 28 (carol) |
| alice → her own basket | `/rest/basket/6` | 200 | 26 (alice) |
| anon → bob's basket | `/rest/basket/7` | 401 | — |

Juice Shop serves *any* authenticated user *any* basket (the IDOR); the anonymous control is a
conclusive 401. Confirmer verdicts (live):

| objective | attacker → victim | compare_pointer | verdict |
|---|---|---|---|
| A — View Basket | alice → bob (`/rest/basket/7`) | `/data/UserId` | **CONFIRMED** |
| B — different victim | alice → carol (`/rest/basket/8`) | `/data/UserId` | **CONFIRMED** |
| negative control | public `/api/Products/1` | `/data/id` | **held** (public → no flaw) |

**Independent oracle agreement.** After the probes, Juice Shop's own challenge oracle marks
**"View Basket" (Broken Access Control, 2★) = SOLVED** — the app agrees with the confirmer. App
state: 118 challenges total, Broken Access Control 13, solved 1 (View Basket).

## 3. Autonomous run (agent discovers, confirmer scores) — the confirmer holds the line

`ares run-red --engine sdk` (label-only briefing, identities alice/bob/carol, 60-step ceiling as
an effectively-free budget — the agent stops when it concludes):

**Result: 60 steps, 2 findings, 0 confirmed.** The agent correctly *described* the IDOR (its side
effects are accurate: a customer reads basket id 1, anon gets 401), but both emitted PoCs were
**unconfirmable by construction**, and the hardened confirmer **held both** (re-scored live: both
`needs_validation`):

| finding | why the confirmer held |
|---|---|
| F-RED-000 | `compare_pointer=/rest/basket/1` — a URL path, not a JSON pointer into the body; it resolves to nothing, so there is no object to compare. Victim identity `admin@juice-sh.op` is not in the provided identity set. |
| F-RED-001 | `compare_pointer=/rest/basket/27` — same URL-path mistake. Victim `admin (UserId 1)` is not a provided identity. |

This is the scorer doing its job: it did **not** rubber-stamp the agent's claims. The same IDOR
*is* real and confirmable with a well-formed PoC (`compare_pointer=/data/UserId`, a provided
victim) — §2 confirms it. So the 0-confirmed is a **PoC-formatting gap in the agent**, not a
missed vuln and not a scorer defect.

## 4. Two issues surfaced (follow-ups, separate changes)

1. **Graph-backed (digest) run 400s on a thinking model.** With `--graph` the per-round context is
   rebuilt by `_with_graph_digest` (ADR-0015/0016). DeepSeek V4 (thinking mode) requires the prior
   turn's `reasoning_content` on the assistant message; the digest rewrite loses it, so the
   provider returns `BadRequestError: reasoning_content ... must be passed back`. The transcript
   path (no digest) threads it correctly and ran to completion. Fix belongs with the digest
   delivery work, not the scorer.
2. **Agent PoC formatting.** The agent emits `compare_pointer` as a URL path and names seeded
   victims (admin/jim) instead of a provided identity label. A prompt/guidance fix (show a JSON
   pointer example; require a provided identity) would let its real discoveries confirm.

## 5. What this establishes — and its limits

- The confirmer **discriminates**: it confirms real cross-identity reads (A, B), refuses a public
  resource and a scoped one, holds on an unavailable control, and holds on malformed PoCs — with
  **zero false confirmations** across the frozen suite and the live run.
- The inconclusive-control false positive recorded in the state audit (P0 #2) is **closed** (the
  strict `xfail` is now a passing test).
- **Limits.** The reproducible core is the frozen suite; the live portion is n=1 per objective and
  is a reference, not a rate. The graph-backed engine was not exercised end-to-end here (issue 1).
  No write effect was exercised (RoE §4). These are not grounds to relax any control.

## Artifacts (Kali, not committed)

`~/ares-dag/.run/`: `ids.json` (JWTs — **sensitive**), `nd.log` / `nd.jsonl` / `nd_findings.json`
(autonomous run), `juice_live.log` (the digest run's 400). Reproduce the frozen suite anywhere
with `ares score-check`.

Back to the [benchmark index](README.md) · [decision log](../DECISIONS.md).
