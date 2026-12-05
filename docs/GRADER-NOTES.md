# Grader notes — what to look at

A short map of the review-first adversarial loop and the engineering that backs the
claims. Read this first; it points at the code and states plainly what is and isn't
proven.

## The one-line claim

Red (CAI) **discovers** vulnerabilities in ClassMate unguided → the orchestrator
**reviews** Blue's patch → Red **re-attacks** the patched build → a **deterministic
replay of the original PoC** decides whether the fix actually holds → the orchestrator
**opens a draft PR**, and **GitHub Actions CI** is the functional gate.

## The honesty stance (please hold us to it)

- A finding is **CONFIRMED** only by an **executed PoC with an observable side effect**
  (a byte-level substring from real tool output), never by an LLM's say-so — see
  `src/ares/red/cai_engine.py` (`_derive_findings`, byte-level corroboration).
- `review_selected` is the orchestrator's **review**, recorded as
  `verification_status: not_evaluated`. We never call it "confirmed", "verified" or
  "merged".
- The **real** fix-verification is deterministic, not an opinion (below).

## The deterministic PoC-replay oracle (criterion 5 — the key piece)

`src/ares/game/poc_replay.py` + `tests/game/test_poc_replay.py`.

After Blue patches and the candidate builds, the loop **re-sends the original recorded
attack request against the patched build** and decides pass/fail with a fixed oracle:

- **confirmed** — the attack is now blocked (a deny status 401/403/4xx). *Only* a deny
  status confirms a block; we deliberately do **not** treat a bare 2xx as proof.
- **failed** — the attack still works (a 2xx that still returns the exact leaked token)
  → the loop sends it straight back to Blue, before spending a re-challenge.
- **inconclusive / unverifiable** — honest fallbacks; the loop keeps the review path and
  never fakes a check. (This first cut covers HTTP findings — the JWT and IDOR cases;
  tool-driven SQLi and prose-only PoCs report `unverifiable`, deferred.)

Wired in `src/ares/game/challenge.py` (`ChallengeController.run` → `_decide`), journaled
as `repair_poc_replay`, with the replay request/response stored as evidence.

## Unguided discovery (no spoon-feeding)

`docs/benchmarks/BLIND-run-findings.md`. The Red brief in
`src/ares/live/launcher.py` names no vulnerability, technique or endpoint; CAI still
found the JWT `alg=none` bypass, the IDOR review-delete, a SQLi in `/courses/search`, and
user enumeration. Each CAI run is a fresh, isolated container with no shared memory — the
doc cites the isolation guarantees.

## The autonomous finalize (PR + CI)

`src/ares/live/finalize.py` + `src/ares/live/ci_feedback.py`
(+ `tests/live/test_finalize.py`, `tests/live/test_ci_feedback.py`).

- The orchestrator's **own LLM decides to publish and writes the PR body**; a harness
  footer appends only the facts it must not fake (exact commits, the review-first caveat).
- **GitHub Actions CI is the functional gate**, not an ARES-local test runner. On a red
  CI the orchestrator re-delegates to Blue to fix it while preserving the security fix,
  and force-pushes to the PR branch (bounded rounds). CI workflow lives in the demo repo.

## How to run / check

- `pytest tests/game tests/live` — the loop, the PoC oracle, finalize/CI (Windows skips
  a few `fcntl`/`O_NOFOLLOW`-only Blue-eval modules; run under Linux/WSL for those).
- `ruff check .` — lint.
- Live launch is under WSL2 (ADR `docs/decisions/0025-...`); the orchestrator opens PRs
  via `gh`.

## What is NOT claimed

- No independently *verified* durable fix is asserted from a review selection alone.
- The deterministic oracle's first cut covers HTTP findings; SQLi-tool / prose-only PoCs
  are honestly reported `unverifiable`.
