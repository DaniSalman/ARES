# ADR 0024 — Reliability + confirmation fixes for the sandboxed CAI Red engine

- **Status:** PROPOSED. This touches the **ratified** Red foundation
  ([ADR 0001](0001-red-agent-foundation.md), `src/ares/red/cai_engine.py`), so it
  needs sign-off from the three named deciders (Dani, Ibrahim, Samer) before it is
  ACCEPTED. It is additive and backward-compatible (new env knobs, defaults on;
  the pinned argv/env contract and all existing tests are unchanged).
- **Date:** 2026-12-05
- **Author:** this session (agent), on owner direction to "fix the engine via the
  decision process" after two consecutive live-loop hangs on ClassMate.
- **Relates to:** [ADR 0001](0001-red-agent-foundation.md) (the ratified
  `CaiRedEngine`), the adversarial-loop Red seam (`src/ares/live/cai_red.py`).

## Context

During live validation of the review-first loop against ClassMate, CAI discovery
wedged **twice in a row** and never recovered:

- **Run 1:** CAI did one recon turn, issued its 2nd DeepSeek request, and that HTTP
  request hung on a half-open socket (`ESTABLISHED :443`, no bytes) for 26+ minutes.
- **Run 2:** CAI ran **254 commands over 32 LLM turns** (a rich trajectory), then
  its next DeepSeek request hung identically; the session log froze mid-run.

Two independent root causes were confirmed by direct observation, not inference:

1. **No per-request LLM timeout.** The engine's only time bound is
   `subprocess.run(..., timeout=self._wall_s)` (whole run, default 3600 s). CAI /
   LiteLLM inside the container set **no** per-request timeout, so one dead socket
   wedges the entire run until the wall clock. DeepSeek itself was healthy
   throughout (direct calls returned in **0.69 s / 0.81 s** from inside the
   sandbox), so this is a transport stall, not a provider outage.
2. **Windows-reserved scratch filename crashes cleanup and destroys the trace.**
   CAI runs in a Linux container with `HOME=/work` bind-mounted to a host
   `TemporaryDirectory`. A CAI shell redirect (`… > nul` / `-o nul`) legally creates
   a file named **`nul`** in that mount. `nul` is a **reserved device name on
   Windows**, so `TemporaryDirectory`'s automatic `shutil.rmtree` throws
   `OSError [WinError 1]` — which propagated out of `run()` and lost the parsed
   `AttackTrace` (0 findings) when the container was force-stopped. A leftover
   `ares_red_*/nul` file on disk confirmed this exactly.

Both defects are in the ratified engine path; neither is fixable from the loop seam.

### Measured facts that bound the thresholds

| Observation | Value |
|---|---|
| Healthy DeepSeek round-trip (direct, in-sandbox) | 0.69–0.81 s |
| Healthy CAI cadence (session rows while progressing) | continuous; 32 turns in a few minutes |
| A wedged request | unbounded (26+ min observed, would reach the 3600 s wall) |

The healthy-vs-wedged gap is enormous (sub-second cadence vs. infinite), so any
stall threshold well above normal inter-turn latency cleanly separates the two.

## Decision points, alternatives, and choice

### DP1 — How to bound a hung LLM request

| Option | Pros | Cons |
|---|---|---|
| **A. LiteLLM `request_timeout` only** (set it in ARES's own `_caiext/sitecustomize.py`, forwarded as `ARES_RED_LLM_TIMEOUT`) | CAI can retry/continue past one dead socket → fuller runs; no mid-run kill | Depends on LiteLLM/provider honoring the global; the 26-min hang shows the default 600 s didn't fire for this path, so it is **not guaranteed** |
| **B. Engine stall-watchdog** (kill the container when the session log is static > `ARES_RED_STALL_S`) | **Guaranteed** bound, independent of CAI internals; finalizes on the captured trajectory (254-command runs yield real findings) | Ends the run at the stall instead of continuing; a too-low threshold could cut a slow-but-live turn |
| **C. Both (A primary, B backstop)** | A often avoids the kill entirely; B guarantees no infinite hang when A is ignored | Slightly more surface (two knobs) |
| D. Lower the wall clock | trivial | caps healthy runs too; still wastes up to the wall on every hang; no partial-trace benefit |

**Choice: C.** B is the load-bearing guarantee; A is a cheap, gated best-effort that
lets healthy runs keep going. Defaults: `ARES_RED_LLM_TIMEOUT=90` s (≫ the ~0.8 s
healthy round-trip, with wide margin), `ARES_RED_STALL_S=240` s (≫ normal cadence;
`0` disables the watchdog and reverts to wall-clock-only).

### DP2 — How to make scratch cleanup robust to reserved names

| Option | Pros | Cons |
|---|---|---|
| **A. Manual bottom-up delete via `\\?\` extended paths**, in a `finally`, never raising | Actually deletes a real `nul`; trace is always returned; leaked dir at worst is harmless | A little more code than `rmtree` |
| B. `shutil.rmtree(ignore_errors=True)` | one line | leaks the whole subtree every time (the `nul` blocks its parent), and masks real errors |
| C. Prevent CAI from creating `nul` | removes the cause | can't reliably constrain an autonomous agent's shell; brittle |

**Choice: A.** Note a subtlety that B/naive-A miss: `os.path.abspath("…/nul")`
itself rewrites the reserved leaf to the device path `\\.\nul`, so the extended
path must be built from `abspath(parent)` + the literal leaf. (A unit test creates
and removes a real `nul` file to prove it.)

### DP3 — How to surface CONFIRMED findings beyond SQLi (auth-bypass, IDOR, SSRF)

Found live after DP1/DP2 landed: a full ClassMate run completed cleanly and CAI
**demonstrated** a JWT `alg=none` auth bypass (forged `sub=1` token → `GET
/professors` → 200 with protected data) and an IDOR (user 2 deleted user 1's
review; list went empty) — but the planner **declined all 10 surfaced findings**,
because `_extract_findings` only recognized `exploit_sqli` dumps and `FOUND:`
secrets. It has no path for auth-bypass / IDOR, so CAI's two genuinely-confirmed
exploits were discarded and only unconfirmed SQLi heuristics reached review. The
loop therefore never reached Blue or the PR step.

| Option | Pros | Cons |
|---|---|---|
| **A. Structured proof convention** — prompt CAI to emit `CONFIRMED: <class> \| <repro> \| <proof>`; the engine confirms ONLY if `<proof>` appears verbatim in an executed tool result | Byte-grounded (keeps ARES rule #2); one small extractor branch + prompt text; covers any class | Relies on the agent emitting the line (a missed line = a missed finding, not a false one) |
| B. First-class `verify_authz` tool (like `exploit_sqli`) | Most robust, fully structured output | Larger build; a new tool + image rebuild per class |
| C. Trajectory heuristic (engine infers forged-token→2xx-on-protected, cross-user→2xx+state-change) | No agent cooperation | Brittle on free-form `execute_code` stdout; easy to mis-confirm |

**Choice: A, refined by the owner into a report-reviewer flow.** Live follow-up
showed CAI does **not** reliably emit a terse proof line even when instructed (it
demonstrated the `alg=none` bypass in two runs and self-reported neither), so a
single machine line is too fragile to gate the loop. The owner redirected to the
flow the review layer was already built for:

- **CAI emits a structured end-of-run report** (`=== ARES FINDINGS ===` with a
  `VULN | POC | EVIDENCE` entry per vuln), prompted in `_build_prompt`.
- **The engine surfaces EVERY reported vuln as a candidate** (`_parse_report_block`
  → `_extract_findings`), never discarding auth-bypass/IDOR. A candidate is
  promoted to `CONFIRMED` only when its EVIDENCE substring (≥ 6 chars) appears
  verbatim in executed tool bytes; otherwise it is surfaced as `NEEDS_VALIDATION`
  **with its PoC intact** so the reviewer can still judge it. `idor`→IDOR,
  `ssrf`→SSRF, `sqli`→SQLI, `auth-bypass`/other→OTHER.
- **The orchestrator (planner) reasons over each candidate + its PoC/report** and
  decides `accept_for_blue` (review-accepted → Blue; never a confirmation claim),
  `ask_red`, `hold` or `decline` — the existing, backend-agnostic review path that
  ARTEX and CAI share.
- **Re-ask Red = re-read first, re-run only if needed** (owner-selected): the
  reviewer reasons over the existing (deep) trajectory first and triggers a fresh
  focused CAI run only on a genuine gap, bounded by the clarification allowance.
  CAI's `steer` (today a no-op) is wired to a focused re-run; ARTEX keeps its live
  steering. Both sit behind the same `steer()` seam, so the flow is identical.

This keeps confirmation byte-grounded (ARES rule #2) while letting the LLM
orchestrator — not a brittle regex — judge credibility, and it is shared by both
Red backends.

## Decision

Add, in `src/ares/red/cai_engine.py` (+ `_caiext/sitecustomize.py`):

1. **Stall watchdog** (`_stall_watchdog`, wired in `_invoke_cai_container`): a daemon
   thread that `docker kill`s the container when `.cai/logs/*.jsonl` stops growing
   for `ARES_RED_STALL_S`; the run then finalizes on the captured trajectory.
2. **LiteLLM request-timeout injection** via `ARES_RED_LLM_TIMEOUT` (forwarded in
   `_container_env`, applied in `sitecustomize`), gated and wrapped so it can never
   break CAI startup.
3. **Reserved-name-safe scratch cleanup** (`_safe_rmtree`): `run()` uses `mkdtemp`
   + a `finally` that deletes via `\\?\` extended paths and never raises.
4. **Report-reviewer surfacing** (`_build_prompt` + `_parse_report_block` +
   `_extract_findings`): CAI emits a structured `=== ARES FINDINGS ===` report; the
   engine surfaces every entry as a candidate (auth-bypass/IDOR/SSRF included),
   CONFIRMED when its EVIDENCE is corroborated verbatim in executed bytes else
   NEEDS_VALIDATION-with-PoC, for the shared orchestrator to judge. The CAI `steer`
   seam re-runs a focused CAI pass only when the reviewer finds a real gap. SQLi/
   secret paths unchanged; ARTEX path untouched.

All three are behind defaults that preserve current behavior for non-Windows,
non-hanging runs; the pinned `_docker_run_argv` / `_container_env` contract and
every existing `tests/red` assertion are unchanged (new tests added).

## Consequences

- A single dead LLM socket no longer wedges a run: CAI usually retries (DP1-A), and
  if not, the watchdog bounds the hang to ≤ `ARES_RED_STALL_S` and the engine still
  returns the findings discovered so far (DP1-B).
- Force-stopping or finishing a run on Windows no longer crashes on a `nul` scratch
  file or loses the trace (DP2).
- **Not ratified.** Until the other deciders sign off, this stays PROPOSED; it is
  reversible (set `ARES_RED_STALL_S=0` and unset `ARES_RED_LLM_TIMEOUT` to restore
  the prior wall-clock-only behavior).
