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

## Prerequisites

- ARES installed with the app extra: `pip install -e ".[app]"` (FastAPI/Starlette).
- A running **ARTEX** at the pinned revision `BaaRai/ARTEX @ e38f58d4…`, as a
  separate process (AGPL/MIT boundary — never vendored). Confirm its runtime
  config before a loop run: `traffic_capture`, `agent_traffic_binding`, LLM mode,
  per-task scope. Pick the worker-prompt variant (stock prompt id 6, or the
  Tier-1 page-source fork prompt id 9) per ADR 0022.
- An authorized target from `docs/RULES_OF_ENGAGEMENT.md` only (e.g. a local
  Juice Shop / DVWA / team-owned staging). **Never production.**
- A git checkout of the application source to repair (the accepted-source parent).

## Wiring the live campaign into the console

The server serves the real campaign when `create_app` is given a
`CampaignSession` and a `campaign_run_fn`. Assemble the collaborators, create the
session **first** (so the driver can share its cooperative control), then build
the driver, then launch:

```python
from ares.app.campaign_session import CampaignSession
from ares.app.server import create_app
from ares.game.journal import Journal
from ares.game.driver import CampaignDriver, FindingWork
# ... plus: GitLayer, Budget, EvidenceStore, ScopeGuard,
#     ArtexAdapter + ArtexHttpTransport (real), BlueAdapter (real BlueSystem),
#     ChallengeController + a real SandboxBuilder, Planner(LiteLLMReviewModel),
#     ReviewController, Campaign.

journal = Journal(run_dir / "game.jsonl", run_id)
session = CampaignSession(
    journal, mode="live", artex_base_url=ARTEX_BASE_URL,
    engagement=ENGAGEMENT, target=TARGET, model=PLANNER_MODEL,
)
driver = CampaignDriver(
    review_controller, blue_adapter, challenge_controller, campaign,
    task_budget=blue_task_budget, structural_scope=SCOPE, challenge_goal=GOAL,
    budgets=(campaign_budget,),
    control=session.control,          # <-- pause/resume/stop reach the driver
)
work: list[FindingWork] = [...]       # imported findings + their qualified-brief policy
app = create_app(campaign_session=session, campaign_run_fn=lambda: driver.run(work))
```

Serve it on loopback only (same as `ares serve`): `uvicorn` with this `app`, bound
to `127.0.0.1`. Open `http://127.0.0.1:<port>/`. The console's existing
start/pause/resume/stop buttons now POST `/api/run`, which drives `session`.

> The real transports (ARTEX HTTP, the Blue sandbox backend) run against live
> services and are configured here, not in this repo's tests. The offline test
> suite exercises the same driver, session, control and projection with fakes;
> the live wiring is identical, only the collaborators differ.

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
