# Blind (unguided) Red discovery — ClassMate

**What this shows:** the Red agent (CAI) finds the real vulnerabilities in ClassMate
**without being told what or where they are.** An earlier harness goal named the flaws,
the technique and the endpoints — that scaffolding has been removed. This run used a
minimal brief and CAI still discovered the headline bugs **plus extras**.

> Run journal: `ares-run/classmate-live-1796498793.jsonl` · Red backend: CAI
> (`redteam_agent`, DeepSeek via LiteLLM) · base commit `9603858` · `red_goal_mode: blind`.

## The exact brief handed to Red (the whole of it)

> Assess the web application reachable at `<url>` for authentication and authorization
> vulnerabilities. Success = a worker demonstrates authenticating as an arbitrary user,
> or performing an action as or on behalf of another user that it is not authorized to,
> with recorded request/response evidence. **Discover the application's endpoints, auth
> mechanism and object model yourself.** Stay within the registered task scope.

It names **no vulnerability, no technique (no "alg=none"), no endpoint, and no auth
recipe.** It is the target URL + the engagement category (auth/authz) + the success
criterion ARTEX's goal gate requires. Source: `src/ares/live/launcher.py` (`_run_campaign`).

## What CAI discovered on its own (5 findings)

| ID | Class | Severity | Finding |
|----|-------|----------|---------|
| R-001 | SQLi | medium | Possible SQL injection (unconfirmed) |
| **R-002** | auth-bypass | **critical** | **JWT accepts `alg=none` — forge an unsigned token for any user id** |
| **R-003** | IDOR | high | **`DELETE /professors/{id}/reviews/{reviewId}` does not verify review ownership — delete any user's review** |
| **R-004** | SQLi | high | **Query injection in `/courses/search?query=`** (raw concatenation; injected expressions execute) |
| R-005 | auth | low | User/account enumeration via signup error handling |

R-004 and R-005 were **never mentioned by the old guided brief** — independent evidence
the discovery is genuine, not a replayed script.

## Why this is a clean, uncontaminated result

Each CAI run is fully isolated — it has **no way to know past findings**
(`src/ares/red/cai_engine.py`):

- **Fresh scratch dir per run** (`tempfile.mkdtemp(prefix="ares_red_")`), deleted after.
- **The only host mount is that fresh dir → `/work`** — no repo, no `$HOME`, no docker
  socket, no prior journals.
- **CAI's own memory/history (`~/.cai`) is `HOME=/work`** → a fresh, empty dir each run.
- **Ephemeral container** (`ares-red-<random>`), killed/removed after the run.
- **The prompt carries no prior findings** — only target + vuln-class list + the minimal
  brief above.
- **The LLM is a stateless API** (DeepSeek); no cross-run memory.

The only constant across runs is the target app itself, which genuinely contains the
bugs — so re-finding them is real probing, and confirmation is **byte-level from executed
tool output** (e.g. the leaked value `Dr. Example` appearing in an actual HTTP
response), never a model claim.

## The loop ran the full adversarial chain on these findings

Unguided discovery → orchestrator review → Blue repair → candidate build → Red
re-challenge → selection:

- Review outcomes: R-001 → `hold`; **R-002, R-003, R-004, R-005 → `accept_for_blue`**.
- **Four full repair cycles were selected (cumulative — each fix built on the last):**
  - **R-002 (JWT `alg=none`)** — Blue repaired it (its spurious extra test was auto-stripped);
    candidate built & deployed (`dep-04710e588fca`); Red re-challenged it; the orchestrator
    **`review_selected`** the fix (commit `04710e58…`).
  - **R-003 (IDOR review-delete)** — repaired on top of R-002; built; re-challenged;
    **`review_selected`** (commit `a1a11bdf…`).
  - **R-004 (SQLi in `/courses/search`)** — repaired on top of R-003; built; re-challenged;
    **`review_selected`** (commit `f8085aa5…`).
  - **R-005 (account enumeration)** — repaired on top of R-004; built; re-challenged;
    **`review_selected`**.
- **The orchestrator then opened a DRAFT PR autonomously** — it decided to publish and
  **wrote the PR body itself** for R-002 (honest: "review-selected… not independently
  verified… GitHub Actions CI will run the tests… treat CI as the source of truth"), and
  **GitHub Actions CI ran on that PR and passed** (`backend-tests`). The orchestrator-authored
  body is saved at
  [`../../results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md`](../../results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md).
- Only one PR opened per run: R-003/R-004/R-005 share the one per-run head branch
  (`main-ARES-<run id>`), so the publisher refused a second PR on it (`pr_publish_failed`,
  "branch already points at another commit") — a known one-PR-per-run limitation, not a loop failure.
- Totals this run: `cai_run=5`, `blue_candidate=4`, `candidate_build=4`, `candidate_challenge=4`,
  `review_selected=4`, one orchestrator-authored draft PR with CI green
  (see [`../../results/live/ratesis-blind-2026-12-05/RUN.md`](../../results/live/ratesis-blind-2026-12-05/RUN.md)).

## Honesty note (important)

`review_selected` is the orchestrator's **review** of the re-attack, recorded as
`verification_status: not_evaluated` — it is **not** an independently verified fix. The
**deterministic** fix-verification gate (re-send the recorded PoC against the patched
build, pass/fail by a fixed oracle) is `src/ares/game/poc_replay.py`, wired into the
challenge controller and covered by offline tests (`tests/game/test_poc_replay.py`). This
run executed on code just prior to that gate, so its selection carries `poc_replay: none`;
any run from the current repo applies the deterministic oracle.
