# ARES review-first loop — live demonstration runbook (R09, §15.3)

> **Audience:** the operator running the professor demonstration.
> This is the launch + walkthrough for the *live* console-visible run of the
> review-first adversarial loop. It is deliberately honest about what the demo
> proves (orchestration and review behaviour) and what it does **not**
> (independently verified repair — that is the stronger profile, §17.3).

## What the demo shows (§15.3 minimum visible flow)

The operator console (`ui/index.html`) renders, in order, from **real journal
events** — not a scripted replay:

1. The run, target, source revision, phase and agent status, with a clear
   **live / recorded / simulated** mode indicator.
2. ARTEX findings/report excerpts and a link to the native ARTEX task (open it
   for the graph, workers and traffic).
3. Planner review decisions, rationale, clarification questions **and the actual
   answers** fed back.
4. Blue's repair status and the actual diff, then the planner's candidate review.
5. Candidate build/deployment, the candidate-bound ARTEX challenge, and the
   outcome: retry, rollback, or **review-selected** continuation, with the
   cumulative round/source identity.
6. Budget/usage, pending work / stop reason, and — only when explicitly
   published — the qualified review package / draft PR link.

Start / pause / resume / stop address the **actual** campaign controller
(cooperative checkpoints), and show *requested* vs *acknowledged* state honestly:
a pause is acknowledged only once the driver has actually blocked at a
checkpoint. Reconnecting or refreshing the browser restores journal-backed
progress; it does not restart anything.

## Repository layout (configure before publishing anything)

Two repositories, kept separate on purpose:

- **ARES** (this repo) — the submitted project: the loop, the launcher
  (`ares.live`), the evaluation docs and the *sanitized* results, which link to
  the application-repair PRs. ARES never contains the ClassMate source or its
  seeded vulns (both are gitignored: `ClassMate.zip`, `/classmate-demo/`).
- **ClassMate demo repo** — a **separate, private** repository, initialized from
  the operator's ZIP, that holds *only* the application (`ClassMate/src`). The
  loop's review-selected fixes land here as **draft PRs**. This is **not**
  Ibrahim's `github.com/lbrahimKhaled/ClassMate` repo — do not target that by
  assumption; create a fresh private repo you own for the demo.

`prepare_classmate()` initializes the local app repo at
`<CLASSMATE_PREP>/ClassMate/src` (committed as the base/accepted parent) and
leaves the gold `fixed/` tree, `poc/` exploits and `REPORT.md` as siblings,
**outside** the repo, so Blue's workspace can never see them (§19.2/§11.1).

To set up the private demo repo (operator step, once):

```bash
# After the first launch has run prepare (or run python -c "from ares.live.classmate
# import prepare_classmate; ..."), the app repo lives here:
cd "<CLASSMATE_PREP>/ClassMate/src"
gh repo create <you>/classmate-demo --private --source . --remote origin   # your repo, not Ibrahim's
git push -u origin main
```

The loop publishes with `head = <base>-ARES` against `base = main` of **that**
repo. Publication is **off** until you confirm the repo: set `CLASSMATE_DEMO_REPO`
and `CLASSMATE_DEMO_BASE`, and `publish_review(..., authorized=True)` is only
called on your explicit go — it opens a **draft** PR and never merges.

## Prerequisites

- ARES installed with the app extra: `pip install -e ".[app]"` (FastAPI/Starlette).
- A running **ARTEX** at the pinned revision `BaaRai/ARTEX @ e38f58d4…`, a separate
  process (AGPL/MIT boundary — never vendored). Auth is a versioned JWT: the
  launcher logs in once via `POST /api/auth/login` (username fixed to `ARTEX`,
  password from `ARTEX_PASSWORD`) and reuses the Bearer token; it then verifies the
  revision + worker-prompt variant via `/api/config`. ARTEX's own model (DeepSeek)
  is internal to ARTEX and does **not** configure the ARES reviewer or Blue.
- **Docker** (Engine + Compose v2+) for building/serving ClassMate candidates.
- A provider key for the ARES reviewer **and** Blue (configured separately from
  ARTEX): e.g. `DEEPSEEK_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`.
- The ClassMate ZIP (team-owned, per `docs/RULES_OF_ENGAGEMENT.md`; **never**
  production). The candidate is served on loopback (`127.0.0.1`), which the scope
  guard allows; the ARTEX control plane and the candidate URL are both fenced.

## Launch (exact commands)

```bash
# 1) Environment — secrets stay in the shell, never in the repo.
export ARTEX_BASE_URL="http://localhost:18787"
export ARTEX_PASSWORD="<your ARTEX password>"          # username is fixed to ARTEX
export CLASSMATE_ZIP="/c/Users/Admin/Documents/AUB/FALL 3/EECE 503P/ARES/ClassMate.zip"
export CLASSMATE_PREP="/c/Users/Admin/Documents/AUB/FALL 3/EECE 503P/classmate-demo"
export ARES_REVIEWER_MODEL="deepseek/deepseek-chat"    # ARES reviewer (not ARTEX's model)
export DEEPSEEK_API_KEY="<key>"                         # the provider the model implies
export ARES_BLUE_ARM="ares-blue"                        # the project's real Blue arm
export ARES_SCOPE_HOSTS="127.0.0.1,localhost"
# Optional, only once you've created the private demo repo and want to publish:
# export CLASSMATE_DEMO_REPO="<you>/classmate-demo"
# export CLASSMATE_DEMO_BASE="main"

# 2) Serve the console wired to the REAL campaign (loopback only).
python -c "import uvicorn; uvicorn.run('ares.live.launcher:create_live_app', factory=True, host='127.0.0.1', port=8799)"
# Open http://127.0.0.1:8799/  — the console's Start/Pause/Resume/Stop drive the
# real controller; the mode reads "[live]".
```

`create_live_app()` runs `LiveConfig.from_env()` first: if a prerequisite is
missing it raises a **specific** error naming it (e.g. `missing live
prerequisites: ARTEX_PASSWORD, DEEPSEEK_API_KEY`) and starts nothing — it never
falls back to a fake. On **Start**, `run_fn` deploys the ClassMate baseline (S0)
in Docker, runs initial ARTEX discovery, imports the findings, and drives the
loop; the browser shows each step from the journal.

> The offline test suite (`tests/live`, `tests/game`) exercises the same driver,
> session, control, projection, auth contract and sandbox command construction
> with fakes; the live wiring is identical — only ARTEX, the LLM provider, Blue
> and Docker are real.

## Modes — and never lying about them

- **live** — a real campaign against a running ARTEX/Blue. The indicator reads
  `… [live]`.
- **recorded** — replaying a *previously real* run's journal. Allowed as a demo
  backup, but it must be labelled `… [recorded]`; never present it as live.
- **simulated** — the descriptive scenario shell (the default `ares serve` with no
  campaign session). It is `… [simulated]`.

The mode travels on every `run_state` event, so the console cannot silently show a
recording as a live run.

## Walkthrough

1. Launch ARTEX, then the ARES console as above. Health: `GET /api/health` shows
   `{"mode":"live","running":false}`.
2. Click **Start**. Watch the finding review, any clarification question and its
   answer, the Blue diff, the candidate build/deploy, the ARTEX challenge, and the
   continuation/rollback decision stream in.
3. Click **Pause**: a "pause requested" log appears immediately; the run state
   flips to `paused` only once the driver reaches its next checkpoint (acknowledged,
   not optimistic). **Resume** continues the real campaign; **Stop** ends it after
   the current step.
4. **Refresh the browser** mid-run: the console reconnects and replays the
   journal-derived history to the current point — it does not restart.
5. Follow an ARTEX task link into ARTEX's own UI for the graph/workers/traffic.
6. On stop, the console shows the stop reason and the honest roll-up: review-selected
   changes (not verified), residual/held/rejected items, and the checks that never ran.
   Publishing the qualified review package as a **draft** PR is a separate, explicitly
   authorized step (`publish_review(..., authorized=True)`); it never merges.

## Honest limits (say these in the demo)

- A **review-selected** working source is **not** a verified or secure repair.
  The verification axis stays `not_evaluated`; the package and console say so.
- A native ARTEX "fixed"/"verified" label is **not** an ARES confirmation.
- The browser-visible live run needs a running ARTEX + Blue; it is the operator's
  to execute against an authorized target. A recording is a labelled backup only.
- Independently verified repair, the full §11.2 gate matrix and §12.3 attribution
  are the stronger profile (§17.3), deliberately not part of this review-first loop.
