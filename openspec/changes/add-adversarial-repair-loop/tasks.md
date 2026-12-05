# Tasks — adversarial repair loop (review-first, R01–R09)

The living todo for this change. Each row is sized to be closeable by one PR
(AGENTS.md §1, `openspec/config.yaml` task rules). Handoff §17.2 is the source.
Check a box only when its code + tests are green.

## R01 — current spec and shared review states  ← IN PROGRESS
- [x] `src/ares/game/contracts.py`: active-profile enum (§2.4), planner action
      vocabulary (§5.1), and the four separate status axes (§6.3) — native
      verdict / planner review / recorded execution evidence / independent
      verification — with invariants that forbid collapsing them.
- [x] `tests/game/test_contracts.py`: a review decision never yields
      `confirmed`; `confirmed` requires executed evidence; `verified_accepted`
      requires a confirmation + gates; profile gates the verified-only actions.
- [ ] `openspec validate add-adversarial-repair-loop --strict` passes.
- [x] Decisions recorded: DP-1 (loop is the main goal, not deferred) and DP-2
      (ARTEX as Red via adapter) resolved by the owner in `design.md`;
      ADR 0022 written; `docs/ARCHITECTURE.md` §3/§7/§8 updated.

## R02 — campaign/controller foundation  ← DONE (local)
- [x] `journal.py` (one state writer, intent-before-action, immutable result
      refs, restart reconciliation), `budget.py` (reservations/settlement),
      `gitlayer.py` (accepted vs provisional source — port Samer's @ `cd3e8f3`),
      `deployments.py` (deployment identity bound to source commit + tree hash).
      Depends on R01. 37 tests (`tests/game/`), ruff + mypy clean.

## R03 — ARTEX adapter and report importer  ← IN PROGRESS (not a verified live link)
- [x] `artex_adapter.py`: adapter logic — translate authorized actions into ARTEX
      API ops and import results — over an `ArtexTransport` Protocol seam (ARTEX
      stays a separate service; never embedded or vendored). Launch/poll/close
      version-bound tasks; import reports/PoCs/available evidence + native status
      with cursors & hashes; `observe_runtime_config()` records prompts/tools/
      `traffic_capture`/`agent_traffic_binding`/scope and **which worker-prompt
      variant is active** (stock vs Tier-1 page-source, ADR 0022 — default
      selected later, never hard-wired). No universal verifier; native labels →
      axis-1 `NativeClaim` only; scope-fenced + journaled. Depends on R02.
- [x] `artex_http.py`: the **concrete pinned-API transport** (httpx) mapping each
      method to the §8.1 verified routes. **Unverified against a live ARTEX** — no
      server reachable from this environment — so it is exercised only by the
      fake-transport tests, not an end-to-end live connection. Effective
      runtime-config is operator-supplied at construction (no single documented
      config endpoint; some config is DB-level per the ARTEX host).
- [x] `import_activity` persists the imported entries to the immutable evidence
      store **before** the advanced-cursor journal event is written, so a crash
      mid-import re-reads from the old cursor rather than skipping (§8.1).
- [ ] **Closure (partial):** `stop_retest_conversation` added (a task pause does
      NOT stop an independent retest conversation, §8.1). Still explicit: full
      phase-closure sequencing (charge/close resulting work before replacement)
      lives with the controller (R07).
- [ ] **Restart reconciliation (explicit, deferred to controller):** the generic
      journal replay exists (R02 `unsettled_intents`), but matching an unsettled
      ARTEX create/steer/retest intent to the live task/conversation state — and
      deciding resume vs. abandon — is controller work (R07), not done here.
- [ ] Live end-to-end connection against the dedicated authorized ARTEX instance
      (auth, real capture/binding on) — needs the running service; out of this
      environment. 25 tests (fake transport). ruff + mypy clean.

## R04 — real planner report review  ← DONE (local)
- [x] `planner.py`: the planner reads the original imported report + evidence
      (`FindingDetail`, not a category/signal pair) and emits one grounded
      `PlannerReview`: `accept_for_blue` / `ask_artex` / `hold` /
      `decline_for_repair`, with cited evidence refs, assumptions and concrete
      questions. **Review acceptance ≠ confirmation** — the module emits only the
      axis-2 review; it never builds `ExecutionEvidence`/`Confirmation`, so an
      accepted finding's verification stays `not_evaluated`. Two honesty guards:
      grounding (a decision may only cite supplied evidence; ungrounded accept →
      held) and selective clarification (`ask_artex` bounded by a per-finding
      allowance + question fingerprints, so the same question is not re-asked).
      Judgement via an injected `ReviewModel` seam.
- [x] `LiteLLMReviewModel` (§5.3): the **concrete production reviewer** over the
      existing LiteLLM dep. Resolves every `EvidenceRef` through the evidence
      store into **actual sanitized content** in the request (IDs/labels alone are
      not the material), untrusted-data system framing, JSON structured output
      with application-side schema validation, bounded retries, and usage
      metering. Invalid output / provider failure / unresolvable evidence →
      explicit `ReviewModelError` → planner HOLD; never an invented acceptance or
      a silent fake-model fallback. Backend is selectable; `OfflineReviewModel`
      kept only for deterministic tests. Depends R01–R03.

## R05 — targeted ARTEX clarification  ← DONE (local)
- [x] `controller.py` (`ReviewController`): **the model proposes, the controller
      acts.** The planner holds no adapter; this controller is the only caller of
      `ArtexAdapter.steer`. For each finding it runs review → (clarify) → decision:
      `ask_artex` sends a targeted, evidence-grounded brief to the task **main
      agent** through the controller, then observes the answer + resulting work
      (`import_activity`), re-imports the finding, and re-reviews. Bounded by the
      per-finding clarification allowance, a hard round cap, question fingerprints
      (never re-ask the same thing), and the budget (reserve before, settle
      after). Validates phase (steerable only in discovery/review), deployment
      binding (a prose clarification never lets an old task probe a new build),
      and task lifecycle (no steering a paused/complete task). An ask that cannot
      continue settles as an explicit HOLD, never an accept. 7 tests. Depends R03–R04.
- [x] **Gap fix — clarification delivers the ACTUAL answer (not a count).** A 202
      ack is acceptance, not completion: the controller tracks the pending
      clarification (`ChatStatus` + `chat_status` on the adapter), waits bounded
      for the turn to settle/error, then re-imports the finding + fresh report +
      bound traffic and persists the worker activity, feeding the reviewer's next
      round the real answer/work as refreshed evidence (dedup by `record_id`, so
      the fresh report replaces the stale one) rather than frozen originals. +1 test.

## R06 — real Blue handoff and review  ← DONE (local)
- [x] `blue_adapter.py`: a **lossless** adapter over `BlueSystem.remediate`
      (`src/ares/eval/blue/protocol.py`) — the whole `RemediationResult` is kept
      on a `BlueCandidate` (diff, final_report, finding_verdict, emitted_tests,
      flagged_instructions, trace_path, usage, budget_exhausted, edit/key
      refusals, retest errors, stopped_by/stop_reason/error_kind, diff_skipped,
      harness_notes — harness notes kept distinct from Blue claims). The
      controller hands in a **current-accepted-parent** workspace; the adapter
      renders the **full qualified brief** (§9.4: policy, violation, required
      behaviour, planner brief, immutable ARTEX report/PoC refs, and the explicit
      *review_accepted; not verified* status). **Explicit candidate identity**
      (id from parent+diff hash); diff/report stored immutably so review sees the
      actual material. **Clarification/revision seam**: a bounded follow-up task
      (no assumed resumable chat) — a clarification asks for explanation and any
      returned patch is a NEW recorded candidate, never a silent replacement;
      `revise` bumps the attempt. Budget reserve/settle with conservative
      overshoot recording (§10.3). 7 tests.
- [x] `planner.review_candidate` (§9.6): the planner reviews the ACTUAL diff/
      result and emits a Blue-review `PlannerReview`
      (`accept_for_red_challenge` / `ask_blue` / `revise_blue` / `hold`) — same
      grounding + selective-clarification guards. `accept_for_red_challenge`
      means "build and challenge", **never** `verified_fixed` (verification stays
      `not_evaluated`). Added to the `ReviewModel` seam (offline + LiteLLM, the
      latter resolving the diff to real content). Depends R02, R04.
      (Controller build/deploy/challenge orchestration of accepted candidates is
      R07.)
- [x] **Gap fix — Blue receives report/PoC CONTENTS, not just ids.**
      `_render_report_evidence` resolves each `report_ref` to its sanitized stored
      content, bounded + untrusted-framed, inlined into the task report (mirrors
      the reviewer's `_evidence_lines`). A required ref that cannot be resolved
      raises `BlueAdapterError` naming it, before Blue is called — Blue is never
      handed an ids-only brief silently. +1 test.
- [x] **Gap fix — partial-missing evidence is explicit (reviewer + Blue).** A
      package where some refs resolve and some do not now raises, naming the
      unresolved refs, instead of proceeding on the resolvable subset with
      placeholders (previously only an all-refs-fail case raised). +1 test.

## R07 — candidate challenge and working continuation  ← DONE (local)
- [x] `challenge.py` (`ChallengeController`): **the model proposes, the controller
      acts** (§5.1, §11.5). Once the planner review-accepts a candidate for the Red
      challenge (`accept_for_red_challenge`, R06), the controller: (1) checks the
      candidate sits on the **current accepted parent** (a stale base is refused,
      never silently resumed, §12.2/§13.2); (2) materialises the exact diff on a
      fresh copy of the accepted source via the git layer (apply → commit) — a
      wrong-base/malformed diff is held, not forced; (3) builds/serves it through a
      `SandboxBuilder` seam, deriving a `PROVISIONAL` `DeploymentIdentity` and
      recording source/tree/image/config identity + real build diagnostics + the
      stored build log, with the accepted parent kept recoverable; (4) provisions a
      **new candidate-bound ARTEX assessment `R1@D-C1`** (scope-fenced on the served
      URL), steers it with a §8.4 challenge brief grounded in Blue's diff/report +
      the historical PoC, and imports the actual result/evidence; (5) the planner
      reviews the challenge result and the controller maps it — accept →
      **`review_selected`** (`Acceptance`, working snapshot advances via
      `git.accept`), ask/revise → retry (rollback to the exact parent, back to
      Blue), hold → rollback + hold.
- [x] **Honesty invariants preserved:** `review_selected` is **never**
      `verified_fixed` — the `Acceptance` carries `verification_status =
      not_evaluated` and an explicit `missing_checks` list (§11.2 gate matrix not
      run, no independent replay, no confirmation). Build failures are kept as
      failures; a rejected candidate leaves the earlier selected source intact
      (rollback to the exact parent). Budget reserve/settle for builds + challenge.
      7 tests (select / build-fail / post-challenge revise+rollback / pre-review
      not-accepted / stale-base / out-of-scope URL / budget-exhausted hold).
      106 game tests; ruff + mypy clean.
- [ ] **Deferred (stronger profile / out-of-env):** the real sandbox build/serve
      (Blue `SandboxBackend`/`ComposeBackend`) behind `SandboxBuilder` — exercised
      offline via a fake, like the ARTEX HTTP transport; the full §11.2 semantic
      gate matrix + §12.3 causal attribution + independent confirmation
      (`verified_accepted`) belong to the verification-enabled extension (handoff
      §17.3), not this review-first change.

## R08 — cumulative rounds, console and publication  ← DONE (local)
- [x] **Cumulative rounds** — `campaign.py` (`Campaign`): every later Blue attempt
      starts from the **current accepted source** (`blue_workspace()` =
      `GitLayer.workspace()`, which tracks the accepted commit that R07's
      `git.accept` advances), so review-selected fixes accumulate and each later
      candidate is built on top of them (§13.2 step 6). Caps (`accepted_round_cap`,
      `repair_attempt_cap`) + explicit `StopReason`s (§14.3); a one-way ledger, not
      a second acceptance authority (git stays the accepted-commit source, journal
      the one state writer).
- [x] **Honest roll-up** — `CampaignSummary` keeps the §14.3 buckets strictly
      separate: review-selected changes (NOT verified), verified durable fixes
      (always empty in review-first — nothing sets the execution axis), residual/
      open, rejected, held, introduced/reopened, and the checks that were never
      executed or failed, plus rounds/spend/stop reason. `has_verified_repair` is
      structurally False here; `budget_spend` reports each resource as an exact
      string (token vs dollar kept apart).
- [x] **Journal-driven console** — `console.py` `project_events()` projects the
      committed journal into Ibrahim's existing event contract (`ares.app.events`);
      deterministic + replayable (reconnect restores journal-backed state, §15.1).
      Every note keeps the distinctions explicit — reported vs review-accepted vs
      executed/confirmed; native ARTEX verdict vs ARES confirmation; diff produced
      vs reviewed vs built/challenged vs **review-selected working source** vs
      verified repair — and never labels a review selection "verified"/"secure". A
      RESULT entry's action is resolved from the intent it settles. `usage_event`
      keeps `*_tokens` apart from non-token steps and never infers dollars.
- [x] **Review package + explicit publication** — `publication.py`: a
      controller-owned immutable `ReviewPackage` tying the requested head to the
      exact reviewed cumulative artifact/base + tested deployment identities +
      evidence + issue/OpenSpec/ADR refs, whose rendered PR body states plainly
      what was NOT verified and which checks never ran (§15.2). Reuses Ibrahim's
      `PullRequestPublisher` and all its protections; a minimal compatible `draft`
      flag was added to `publish()`. `publish_review()` refuses unless the operator
      authorizes it, blocks on a secret-scan hit, and refuses a publisher bound to
      a different selection; it opens a **draft** PR and never merges. 19 new tests
      (6 campaign / 6 publication / 7 console); 27 existing publisher tests still
      pass; 125 game tests; ruff clean; mypy clean for the new modules.

## R09 — first-version demonstration and failure tests  ← LOOP BUILT (local); LIVE ACCEPTANCE PENDING
- [x] **End-to-end driver** — `driver.py` (`CampaignDriver`): the §17.4 review-first
      loop wired across R03–R08. For each finding: review (+clarify) → on
      `accept_for_blue`, Blue repairs on the **current accepted source** → candidate
      build + candidate-bound ARTEX challenge + post-challenge review → fold into the
      campaign (R08); a selection advances the accepted commit so the next finding's
      Blue workspace is cumulative. `prepare_package` assembles the qualified review
      package from committed state. Proves orchestration/review behaviour (milestone
      #2, §19.1), never verified repair. 2 E2E tests (select / declined-never-reaches-Blue).
- [x] **§18 failure-mode tests** — the review-first required cases + execution-safety
      boundaries: coherent complex report reaches Blue without a typed validator;
      contradiction → a concrete ARTEX question; Blue prose checked against the actual
      diff (empty diff not accepted); clarification not compulsory when adequate;
      unsupported confidence never becomes `confirmed` (and `confirmed` structurally
      requires executed evidence); review-selected can never be recorded as
      `verified_accepted`; fabricated evidence id fails closed (held); out-of-scope
      target refused at the execution boundary. 8 tests.
- [x] **Live demo UI wiring (§15.3)** — `app/campaign_session.py` (`CampaignSession` +
      `ThreadingControl`): runs the real driver in a worker thread and bridges the
      committed journal to Ibrahim's event contract via `console.project_events`
      (prefix-stable delta broadcast; reconnect replays journal-backed history).
      start/pause/resume/stop address the **actual** controller through a cooperative
      checkpoint seam on the driver; pause is *acknowledged* only once the driver
      blocks (requested-vs-acknowledged shown honestly). A live/recorded/simulated
      mode indicator travels on every `run_state`. `console.project_events` gained
      ARTEX native-task links. `server.create_app` takes an optional
      `campaign_session` + `campaign_run_fn` so `/ws` and `/api/run` drive the real
      campaign (the descriptive scenario stays the default). 6 session tests + 3
      fastapi-guarded server tests (skip without the `app` extra; the existing 27
      publisher + server tests still pass). Runbook: `docs/DEMO-adversarial-loop.md`.
- [x] **Concrete live launcher for ClassMate** — `src/ares/live/`: `artex_auth.py`
      (JWT login + instance verify; **verified live** against the operator's ARTEX at
      `localhost:18787` — revision `e38f58d4` confirmed, contract exercised),
      `compose_sandbox.py` (a real `SandboxBuilder` that rebuilds/serves the
      candidate from Blue's patched source via Docker Compose; the generated compose
      **passes `docker compose config`** against the real extracted source),
      `classmate.py` (extracts the ZIP and roots the app git repo at `ClassMate/src`
      only, structurally fencing the gold `fixed/`, `poc/` and `REPORT.md`; the real
      app repo is initialized — 290 files, node_modules excluded), and `launcher.py`
      (`LiveConfig.from_env` with precise blockers; `default_components` builds real
      ARTEX + LiteLLM reviewer + real Blue arm + ComposeSandbox + git; `run_fn`
      deploys S0, runs ARTEX discovery/import, drives the loop; `create_live_app`
      uvicorn factory). 20 `tests/live` tests (contract/command/fencing/config/glue).
      Repo layout: a **separate private ClassMate demo repo** (not Ibrahim's) is the
      PR target; ARES stays the submitted project; publication stays OFF until the
      operator confirms the repo. Runbook updated with exact launch commands.
- [ ] **Live acceptance demonstration (operator step — R09 not complete until done):**
      run `create_live_app` with `ARTEX_PASSWORD` + a provider key (`DEEPSEEK/ANTHROPIC/
      OPENAI_API_KEY`) set, drive the full flow in the browser, verify controls +
      reconnect, save the journal, and open the draft PR to the private demo repo.
      Current blockers (identified, not faked): `ARTEX_PASSWORD` + the reviewer/Blue
      provider key are unset in this environment; the browser run and the long Docker
      build of the Java backend are the operator's to execute. 141 game + 20 live
      tests; ruff clean; mypy clean for the new modules.
- [ ] **OpenSpec:** `openspec validate --strict` not run — the CLI is not installed in
      this environment, and the change carries no `specs/` delta yet (handoff treated
      as the explore phase). Install the CLI (or add a spec delta) before archiving.

---
Deferred (NOT this change): the T-series executed-verification extension
(independent confirmation, full gate matrix, attribution, sealed eval,
`verified_accepted`). See handoff §17.3.
