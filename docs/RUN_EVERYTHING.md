# Run everything, end to end

One page that maps every runnable part of ARES, from "no keys, offline" to the full
live loop, plus where the target app (ClassMate / "Ratesis") comes from and how it is
stood up. Deeper detail lives in [`DEMO-adversarial-loop.md`](DEMO-adversarial-loop.md)
(live runbook), [`decisions/0025-run-live-loop-under-wsl2.md`](decisions/0025-run-live-loop-under-wsl2.md)
(why the live loop runs under WSL2), and [`GRADING.md`](../GRADING.md).

> **Authorization first.** ARES runs real security tooling and may only point at hosts
> in [`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md); scope is enforced in code at the
> tool layer. Everything below targets loopback only.

---

## Part 0 — Offline, no keys, no Docker (anyone can run this)

Proves the code behind the claims. ~1 minute.

```bash
python -m venv .venv && . .venv/Scripts/activate   # bin/activate on macOS/Linux
pip install -e ".[dev]"
ruff check .
pytest -q                     # core suite
make reproduce                # the exact lint + tests behind GRADING.md's claims
openspec validate --all
```

On Windows a handful of POSIX-only tests skip/fail (process groups, `O_NOFOLLOW`,
symlinks); run under Linux/WSL for the full set. `make reproduce` is the grader's
headline check.

## Part 1 — The operator console (the UI), no backend

The console is a single self-contained file. Just open it:

```bash
# open ui/index.html in any browser — no build, no server, no deps
```

With no backend reachable it falls back to a built-in **demo scenario** and animates the
Red ↔ Orchestrator ↔ Blue loop (header reads "simulated"). To talk to a real backend
instead:

```bash
pip install -e ".[app]"
ares serve        # http://127.0.0.1:8787/  (loopback only)
```

`ares serve` streams a descriptive offline scenario; the **live** launcher (Part 3) wires
the console to a real campaign.

## Part 2 — ClassMate (the target app, a.k.a. "Ratesis")

ClassMate is a **separate, private, deliberately-vulnerable** Spring-Boot app (Java 17 +
Postgres; it is *not* vendored into this repo). ARES never needs you to run it by hand —
the loop stands up each candidate itself — but for reference:

- **Where it comes from.** You provide it as `ClassMate.zip` (path in `CLASSMATE_ZIP`).
  `ares.live.classmate.prepare_classmate()` extracts it and initializes a local git repo
  at `ClassMate/src` (the accepted baseline S0). The gold `fixed/` tree, `poc/` exploits
  and reports are kept as siblings, never inside the repo (fenced).
- **How the loop runs it.** `ares.live.compose_sandbox.ComposeSandbox` builds and serves
  the app (and each Blue candidate) with Docker Compose on loopback — backend + a Postgres
  service + Mailpit for the signup OTP. The Red sandbox reaches it via the Docker gateway;
  scope is re-checked at the candidate URL.
- **Standalone (optional, in the ClassMate repo, not here).** The app ships its own
  `docker-compose.yml`; `docker compose up` in the ClassMate checkout runs it, given a
  Postgres datasource and the three env vars that have no default (`SMTP_USER`,
  `SMTP_PASS`, `JWT_SECRET` — any non-empty values let the Spring context load).

## Part 3 — The full live loop (Red → review → Blue → re-attack → PR → CI)

This is the real end-to-end run: unguided CAI discovery, orchestrator review, Blue repair,
Red re-challenge, review-selected, an orchestrator-authored draft PR, and GitHub-CI feedback.

**Prerequisites**
- **WSL2 / Linux** (ADR-0025 — Blue's host-side sandbox runs natively there).
- **Docker** (Engine + Compose v2) for building/serving ClassMate candidates and the Red sandbox.
- **A provider key** for the ARES reviewer + Blue: `DEEPSEEK_API_KEY` (or ANTHROPIC/OPENAI to match the model).
- `ClassMate.zip`. For PR publication, a **separate private** demo repo and `gh` authenticated as you.

**Environment (the CAI-backed path we actually ran)**

```bash
export RED_BACKEND="cai"                      # sandboxed CAI Red (ADR-0023); "artex" is the alt backend
export CLASSMATE_ZIP="/path/to/ClassMate.zip"
export CLASSMATE_PREP="/path/to/classmate-demo"
export ARES_REVIEWER_MODEL="deepseek/deepseek-chat"
export DEEPSEEK_API_KEY="…"
export ARES_SCOPE_HOSTS="127.0.0.1,localhost,172.17.0.1"
# Generous budgets for a full run:
export ARES_RED_WALL_S="3600" ARES_RED_STALL_S="240"
export ARES_BLUE_TASK_TOKENS="1500000" ARES_BLUE_POOL_TOKENS="15000000" ARES_BLUE_WALL_S="5400"
# Autonomous publication + GitHub-CI feedback (opt-in):
export CLASSMATE_DEMO_REPO="<you>/classmate-demo" CLASSMATE_DEMO_BASE="main"
export ARES_PUBLISH_AUTHORIZED="1" ARES_ORCHESTRATOR_PR="1" ARES_CI_FEEDBACK="1"
export ARES_RED_CONTAINER_USER="$(id -u):$(id -g)"   # native Linux: own the /work bind mount
```

**Launch + drive**

```bash
# Serve the console wired to the REAL campaign (loopback only):
python -m uvicorn ares.live.launcher:create_live_app --factory --host 127.0.0.1 --port 8799
# Open http://127.0.0.1:8799/  → header reads "[live]".
# Start the run (console Start button, or):
curl -s -X POST http://127.0.0.1:8799/api/run -H 'Content-Type: application/json' -d '{"action":"start"}'
```

`create_live_app()` validates prerequisites first and refuses with the exact missing
variable rather than starting half-wired. The run deploys S0, runs blind CAI discovery,
imports findings, and drives the loop; the console streams it live. For PR publication the
GitHub repo needs a CI workflow (e.g. `./mvnw test` against a Postgres service) so the
orchestrator's CI-feedback loop has a gate to read.

## Part 4 — What you get, and the recorded evidence

- Live, in the console: discovery → findings → review decisions → Blue diff → candidate
  build/deploy → Red re-challenge → `review_selected` → an orchestrator-authored **draft
  PR** → GitHub-CI status.
- Recorded from our run (no setup needed to read):
  [`results/live/ratesis-blind-2026-12-05/RUN.md`](../results/live/ratesis-blind-2026-12-05/RUN.md),
  [`benchmarks/BLIND-run-findings.md`](benchmarks/BLIND-run-findings.md), and the
  orchestrator's own PR body in
  [`results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md`](../results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md).

## Reproduction handoff — what to give the grader

To let the grader run ARES **against ClassMate**, hand over three things:

1. **This repo** (clone of `main`) — the ARES system + this guide.
2. **The ClassMate app** — shipped in this repo at
   [`labs/classmate-app/ClassMate-app.zip`](../labs/classmate-app/ClassMate-app.zip):
   the deliberately-vulnerable app **source only** (`backend/`, `frontend/`, …, and its
   `docker-compose.yml`). It **excludes the gold answer key** (`fixed/`, `poc/`,
   `REPORT.md`, `VERIFICATION.md`) so the grader evaluates discovery, not a solution sheet.
3. A **`DEEPSEEK_API_KEY`** (or the matching provider key) for the live loop in Part 3.

**Grader quick path (least setup):**
- *Read-only, instant:* open `ui/index.html` (Part 1) and read
  `results/live/ratesis-blind-2026-12-05/RUN.md`.
- *Offline reproduce:* Part 0 (`make reproduce`) — no keys, no app.
- *Run ClassMate itself:* unzip `labs/classmate-app/ClassMate-app.zip`, then in it:
  ```bash
  SMTP_USER=ci@example.test SMTP_PASS=x JWT_SECRET=ci-only-placeholder-0123456789abcdef \
    docker compose up --build        # backend + Postgres + Mailpit on loopback
  ```
  (those three vars have no default; any non-empty values let the Spring context start.)
- *Full live loop against it:* follow Part 3 with `CLASSMATE_ZIP` pointing at the same app
  zipped as the loop expects (`ClassMate/src/…`).

## Honesty notes

- A finding is **confirmed** only by an executed PoC with an observable side effect; a
  repair is **`review_selected`**, not independently verified, unless the deterministic
  PoC replay ([`../src/ares/game/poc_replay.py`](../src/ares/game/poc_replay.py)) blocks
  the original attack on the patched build.
- The live loop needs real keys, Docker and the private app, so it is not reproducible
  from this repo alone; Part 0 is. The console in Part 1 shows the UI with no setup.
