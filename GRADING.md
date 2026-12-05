# Grading guide: start here

**Path: Application (Path A).** ARES is a system a security or development team
points at its own authorized staging app. Red proves vulnerabilities with an
executed PoC, Blue drafts a patch, Red attacks the patched build again, and a draft
PR goes to a human for review. Our pre-registered Blue study is used as evidence
inside criteria 3, 4, 5 and 8.

Version graded: `main` @ the `submission/final` branch of this PR (merges to `main`). Every claim below links to a file on
`main`. Work still in progress is labelled "in progress, not claimed".

## The first ten minutes

**Who needs this?** A small team shipping a web app without a dedicated security
engineer. Today they rely on a periodic external pentest or a scanner; findings arrive
weeks later, unproven, and someone still has to write the fix. ARES proves each
finding against the running app and hands back a reviewed patch the same day.

**What to try (offline, no keys, a few minutes):**

```bash
pip install -e ".[dev,app]"
make reproduce
```

Expected: lint clean; 261 Python tests and 5 console tests pass, in about a minute,
on Linux and Windows (measured 2026-12-05 on the loop branch; see `make reproduce`). The full core suite in CI is larger; on Windows, 8 of its platform-specific
tests fail (POSIX process groups, `O_NOFOLLOW`, symlinks).

**One representative case (live, recorded):** a blind run on Ratesis, our
seeded-vulnerability app (private source, run on loopback only). Red was given only the
URL and the instruction to assess it. It reported 5 findings; Blue patched R-002 (JWT
alg=none) and then R-003 (cross-user review delete), each on top of the last. Red
re-attacked each patched build, and the orchestrator review-selected both
(`review_selected`; not independently verified). R-004 was still being re-challenged when
we exported the run. Full record:
[`results/live/ratesis-blind-2026-12-05/RUN.md`](results/live/ratesis-blind-2026-12-05/RUN.md).
Baseline: the Blue study's `baseline-harness`, a single-loop agent with the same model
and budget (criterion 4).

**Where it fails:** an earlier Red prompt named the flaw classes and routes (commit
`e638486`), so those runs weren't blind. We found this in the traces, removed the hints in
commit `5d6ff3d` and re-ran blind (criterion 7). Also: Blue sometimes stops on its token
budget with a partial patch. In the blind run, R-003's patch stopped on budget
(`stopped_by: budget`) and was still review-selected after Red's re-attack. This is why
`review_selected` is not `verified`, and why the deterministic PoC replay
([`src/ares/game/poc_replay.py`](src/ares/game/poc_replay.py)) is now the fix gate.

## Where things are

| You want | Look in |
|---|---|
| Architecture: agent decisions, deterministic checks, human authority | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| API and event contracts | [`docs/API.md`](docs/API.md), [`src/ares/app/events.py`](src/ares/app/events.py), [`src/ares/game/contracts.py`](src/ares/game/contracts.py) |
| Failure Matrix | [`docs/FAILURE_MATRIX.md`](docs/FAILURE_MATRIX.md) |
| Threat model | [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md) |
| Authorization and scope | [`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md) |
| Evaluation plan and Blue pre-registration | [`docs/EVALUATION.md`](docs/EVALUATION.md) §7 |
| Blue confirmatory result | [`labs/blue/CONFIRM_RUN_PROGRESS.md`](labs/blue/CONFIRM_RUN_PROGRESS.md) |
| Red benchmarks | [`docs/benchmarks/README.md`](docs/benchmarks/README.md), [`docs/benchmarks/red-agent-cai-vs-artex.md`](docs/benchmarks/red-agent-cai-vs-artex.md) |
| Decisions (ADRs) | [`docs/DECISIONS.md`](docs/DECISIONS.md), [`docs/decisions/`](docs/decisions/) |
| Grader notes (map of claims) | [`docs/GRADER-NOTES.md`](docs/GRADER-NOTES.md) |
| Blind (unguided) Red discovery | [`docs/benchmarks/BLIND-run-findings.md`](docs/benchmarks/BLIND-run-findings.md) |
| Specs | [`openspec/`](openspec/) |
| Live demo runbook | [`docs/DEMO-adversarial-loop.md`](docs/DEMO-adversarial-loop.md) |

---

## Criterion by criterion

Each section gives the claim, the evidence, a check, and the known gap. Self-scores are
our honest estimates.

### 1. User and workflow (self-score: 2)
- **Claim:** the user is a team owning a web app and a staging environment; the task is
  "find what an attacker can actually exploit, and fix it before release".
- **Evidence:** the README; the Ratesis case in `RUN.md` (today's path: scanner or
  pentest report → manual triage → manual fix; ours: proven finding → reviewed patch → PR).
- **Known gap:** no published figures on pentest frequency or cost; one case only.

### 2. Success and user value (self-score: 4)
- **Acceptance test:** a vulnerability is **confirmed** only when an executed PoC produces
  an observable side effect ([`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md)).
  A fix is accepted by Blue's `strict_fix` (EVALUATION §7): the PoC and its variants fail
  on the patched build and the functional checks still pass.
- **Wrong-result cost:** a false confirm wastes a developer's time; a false fix ships a
  live vulnerability. So the loop keeps four separate status axes and never labels a
  review-selected patch "verified"
  ([`src/ares/game/contracts.py`](src/ares/game/contracts.py),
  [`tests/game/test_contracts.py`](tests/game/test_contracts.py)).
- **Threshold on fresh cases:** `strict_fix` on 13 held-out cases
  ([`labs/blue/heldout_cases.yaml`](labs/blue/heldout_cases.yaml)).
- **When a person must review:** always before merge. ARES opens a **draft** PR and
  never merges ([`tests/live/test_finalize.py`](tests/live/test_finalize.py)).

### 3. Agentic design (self-score: 4)
- **Agent decisions:** Red's next probe (CAI); the orchestrator's review of each finding
  (`accept_for_blue` / `ask` / `hold` / `decline`) and of each patch; Blue's patch
  strategy.
- **Deterministic checks:** the scope guard ([`src/ares/scope/`](src/ares/scope/)); the
  grounding guard (an accept must cite real evidence:
  [`tests/game/test_failure_modes.py`](tests/game/test_failure_modes.py)
  `test_fabricated_evidence_id_is_held_not_accepted`); the controller (the model
  proposes, the controller acts); the secret scan before publication.
- **Human authority:** the Rules of Engagement allowlist, the publish authorization
  (`ARES_PUBLISH_AUTHORIZED`), and the PR merge.
- **Simpler design, same cases:** `baseline-harness` (a single loop) vs `ares-blue-v2-sweep`
  on the 13 held-out cases: 7/13 vs 13/13 at the junior report tier
  ([`labs/blue/CONFIRM_RUN_PROGRESS.md`](labs/blue/CONFIRM_RUN_PROGRESS.md), "Primary,
  secondary, claim").
- **Known gap:** no pair of traces showing one decision that changed an outcome.

### 4. Baseline and test design (self-score: 4)
- Same cases, model, temperature and budget for every arm; deviations are listed
  (CONFIRM_RUN_PROGRESS "Deviations").
- Provenance: HTB reconstructions ([`labs/htb/`](labs/htb/)), XBEN, and private seeded
  cases (opaque ids only).
- Final cases protected from tuning: held-out register plus an isolation test
  ([`tests/blue/test_heldout_isolation.py`](tests/blue/test_heldout_isolation.py)).
- Bias checks: XBEN reported as contaminated and descriptive only; the tier effect is
  disclosed (the primary contrast comes from the junior tier; mid and expert are at
  ceiling).
- Red: blind runs, confirmed vs discovered scored separately, confounds listed
  ([`docs/benchmarks/red-agent-cai-vs-artex.md`](docs/benchmarks/red-agent-cai-vs-artex.md)).
- **Known gap:** the freeze tag `blue-eval-prereg-v1` is not published..

### 5. Task completion (self-score: 4)
- **Blue, graded by deterministic oracles, not by an LLM:** junior tier,
  `ares-blue-v2-sweep` 13/13 vs `baseline-harness` 7/13; exact one-sided p = 0.0156;
  difference +0.462, 95% cluster-bootstrap CI [+0.231, +0.769]; one repetition per cell.
  Holm-adjusted secondary contrasts do not survive (smallest 0.2188). Source:
  CONFIRM_RUN_PROGRESS.
- **Red:** on OWASP Juice Shop (blind), our CAI byte-confirmed 17 vulnerabilities
  (27 discovered); ARTEX reported 14 (11 reproducible), none self-verified
  (red-agent-cai-vs-artex.md). ARTEX alone: crAPI 19 findings (BENCH-006).
- **Live loop:** 5 findings reported blind. R-001 (a possible SQLi) was flagged unconfirmed and held. R-002 (JWT alg=none) and R-003 (cross-user review delete) were patched by Blue and review-selected, cumulatively; R-004 (query injection in course search) was mid re-challenge at export. No fix is claimed `verified`. Full record: [`results/live/ratesis-blind-2026-12-05/RUN.md`](results/live/ratesis-blind-2026-12-05/RUN.md).
- **Known gap:** Blue raw outputs are private, so they can't be re-derived offline.
  The deterministic PoC replay now exists (`src/ares/game/poc_replay.py`, `tests/game/test_poc_replay.py`) and is the real fix gate; the live run predates it, so its fix verdict is review plus Red re-attack (`review_selected`), not the replay oracle.

### 6. Tools, state, and interface (self-score: 4)
- **Contracts:** [`docs/API.md`](docs/API.md); typed events in `events.py`; status axes
  in `contracts.py`; the ARTEX and Blue adapters behind protocol seams.
- **Malformed or stale input at real interfaces:** malformed reviewer output is held,
  never accepted (`tests/game/test_planner.py::test_malformed_output_holds_and_never_accepts`);
  CI status that can't be parsed is reported as unknown
  (`tests/live/test_ci_feedback.py::test_poller_unknown_on_bad_json`); a stale base is
  refused (`tests/game/test_challenge.py::test_stale_base_is_refused_without_building`);
  `/api/run` with an unknown action returns 400; start with no wired driver returns 409
  (`tests/app/test_campaign_server.py::test_start_without_a_wired_driver_is_refused`).
- **State:** the journal is the single state writer; a browser reconnect replays journal
  history without restarting the run.

### 7. Traces and diagnosis (self-score: 4)
- **Trace:** every run writes an intent/result journal with evidence hashes; the redacted
  live run is in `results/live/ratesis-blind-2026-12-05/`.
- **Fault located from traces, fixed, retested:**
  1. The Red engine hung for 26+ minutes on a dead socket, and a Windows-reserved
     `nul` file destroyed the trace on cleanup. Diagnosed from the session log, fixed with
     a stall watchdog, a per-request timeout and safe cleanup
     ([`docs/decisions/0024-red-engine-hang-and-cleanup-guards.md`](docs/decisions/0024-red-engine-hang-and-cleanup-guards.md);
     `tests/red/test_cai_sandbox.py::test_stall_watchdog_kills_when_log_stays_static`).
  2. The hinted discovery prompt: see "Where it fails" above.

### 8. Operating constraint and cost (self-score: 4)
- **Constraints:** a dollar cap (spend ledger with reserve and settle), a token cap per run,
  and wall-clock time.
- **Measured and varied:** cost and wall time per run across three report tiers and
  sweep vs no-sweep (CONFIRM_RUN_PROGRESS results table). Total spend $8.07 of an
  $11.50 cap. Red: cost and time per tool and model (red-agent-cai-vs-artex.md).
- **Where it changes the recommendation:** `ares-blue-v2` without the sweep fixes 13/13 at
  junior with 0 limit stops at $0.0171 per run; the sweep costs about 3.5× more ($0.0592) for
  the same count (5 limit stops). So we recommend no sweep.
- **Live loop:** 1,899,583 tokens recorded (mostly Blue's R-002 patch, 417,441); wall time 57 min (see RUN.md)..
- **Known gap:** cost per *successful* task isn't stated separately.

### 9. Failure handling (self-score: 4)
- [`docs/FAILURE_MATRIX.md`](docs/FAILURE_MATRIX.md): each row has a trigger, the
  expected and actual behaviour, the fallback, what the user sees, and a test id.
- **Harder variation:** a crash after the PR head was already pushed, then a repeat, leaves
  one PR (`tests/app/test_pull_requests.py::test_recovers_when_the_exact_head_was_already_pushed`);
  red CI → Blue → green, and a stop when Blue can't fix it (`tests/live/test_finalize.py`).

### 10. Security and human control (self-score: 4)
- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md): threats → controls → tests → residual risk.
- **Protected action:** acting on an out-of-scope host. It's refused before any engine runs
  (`tests/app/test_orchestrator_red_wiring.py::test_run_red_live_denies_out_of_scope_without_running_engine`),
  at the ARTEX boundary, and at the candidate URL (with rollback). Legitimate loopback
  targets proceed (`tests/test_scope_guard.py::test_allows_in_scope`).
- **Secrets:** publication is blocked on a secret-scan hit
  (`tests/game/test_publication.py::test_package_scans_for_secrets_and_blocks_a_leak`).

### 11. Error analysis and regression (self-score: 3)
- Failures grouped by consequence in the Failure Matrix. Agent mistakes (hinted-prompt
  dependence; Blue budget stops) are kept apart from infrastructure faults (hung socket,
  Windows `nul`, missing mail server for OTP signup) and grader faults (XBEN-053 grader
  repair, CONFIRM_RUN_PROGRESS deviation 5).
- Each fixed fault has a regression test (ids in the Failure Matrix).
- **Known gap:** remaining failure frequency is not measured over repeated live runs.

### 12. Engineering quality (self-score: 4)
- **Modules:** `app/` (server, console), `game/` (loop controller), `live/` (launcher and
  sandbox), `red/`, `eval/blue/`, `scope/`. Config is in env vars, `.env.example` and
  `configs/`.
- **A test catching a broken contract:** adding the `candidate` event changed the event
  contract, and `tests/app/test_events.py` failed until updated (commit `79acc3f`).
- **CI:** ruff, pytest core, node console tests, OpenSpec validation (53/53 green).
  Process: GitHub Projects, epics, stories and tasks, OpenSpec changes, ADRs.

### 13. Reproducibility and report (self-score: 3)
- `make reproduce` (offline), the version SHA above, the inputs and configuration in the
  demo runbook, and results linked per claim.
- **Known gap:** no standalone technical report; Blue raw outputs are private; the live
  run needs DeepSeek, Docker and the private app.

---

## Makefile snippet: `make reproduce`

```make
reproduce:  ## offline: lint + the tests behind every GRADING.md claim (no keys, no network)
	ruff check .
	pytest -q -o faulthandler_timeout=120 tests/test_scope_guard.py tests/game tests/live \
	  tests/app/test_pull_requests.py tests/app/test_campaign_server.py tests/app/test_events.py \
	  tests/red/test_cai_engine.py tests/red/test_cai_sandbox.py tests/app/test_orchestrator_red_wiring.py
	node --test tests/app/console.test.cjs
```
