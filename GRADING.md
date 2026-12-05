# Grading guide: start here

**Path: Application (Path A).** ARES is a system a security or development team
points at its own authorized staging app. Red proves vulnerabilities with an
executed PoC, Blue drafts a patch, Red attacks the patched build again, and a draft
PR goes to a human for review. Our pre-registered Blue study is used as evidence
inside criteria 3, 4, 5 and 8.

Version graded: `main` @ the `submission/final` branch of this PR (merges to `main`). Every claim below links to a file on
`main`. Work still in progress is labelled "in progress, not claimed".

**Technical report:** [`docs/REPORT.md`](docs/REPORT.md) (problem, system, evaluation,
results, cost, failures, limits). This guide maps the same evidence onto the 13 criteria.

## The first ten minutes

**Who needs this?** Small teams of 2 to 4 people, some of them non-technical, who now ship
and deploy real products with coding agents such as Claude Code and Codex. Two years ago
a deployed product needed developers, QA and a security specialist. Now a small team ships
code faster than anyone reviews it, and attackers use the same agents to look for weak apps
at scale. A pentest costs thousands of dollars and comes once or twice a year at best. ARES
attacks the team's own authorized staging app the way a real attacker would, proves each
finding with an executed exploit, has Blue patch it, attacks the patched build again, and
opens a draft PR for a human to merge. The app gets hardened before a real attacker finds
the flaw.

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
alg=none), then R-003 (cross-user review delete), then R-004 (query injection in course
search), then R-005 (account enumeration), each on top of the last. Red re-attacked each
patched build, and the orchestrator review-selected all four (`review_selected`; not
independently verified). The orchestrator then opened a draft PR on its own, and GitHub CI
passed on it (body: [`orchestrator-PR-R002.md`](results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md)).
Limit: one PR per run, so R-003 to R-005 share that run's branch. Full record:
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
| Run everything end-to-end (incl. ClassMate) | [`docs/RUN_EVERYTHING.md`](docs/RUN_EVERYTHING.md) |

---

## Criterion by criterion

Each section gives the claim, the evidence, a check, and the known gap. Self-scores are
our honest estimates.

### 1. User and workflow (self-score: 4)

- **User:** a 2–4 person startup that builds and deploys a web app mostly with coding agents.
  It has no security engineer and no budget for a pentest each release.
- **Task:** before each release, find what an attacker can actually exploit in the
  team's own app, and get a fix the team can review and merge.

**Who faces this, and how often (published evidence):**

| Fact | Figure | Source |
|---|---|---|
| Small teams now ship mostly AI-written code | About 25% of Y Combinator's Winter 2025 batch had codebases about 95% AI-generated (YC managing partner, March 2025) | [TechCrunch, 2025-03-06](https://techcrunch.com/2025/03/06/a-quarter-of-startups-in-ycs-current-cohort-have-codebases-that-are-almost-entirely-ai-generated) |
| That code is often insecure | In 45% of 80 coding tasks across 100+ LLMs, generated code contained an OWASP Top 10 flaw; newer or larger models did no better | [Veracode 2025 GenAI Code Security Report](https://www.veracode.com/resources/genai-code-security-report/) |
| Deployed AI-built apps ship with broken access control | Insufficient row-level security in apps generated by an AI app builder let unauthenticated attackers read or write the app's database, CVSS 9.3 (CWE-863). A scan found 170 of 1,645 such apps (10.3%) exposed | [NVD CVE-2025-48757](https://nvd.nist.gov/vuln/detail/CVE-2025-48757); scan figures via [Superblocks](https://www.superblocks.com/blog/lovable-vulnerabilities) |
| Attackers now use coding agents | One actor used Claude Code to automate reconnaissance, credential harvesting and network intrusion against 17 organizations (Aug 2025). In another campaign, AI performed an estimated 80–90% of the work (Nov 2025) | [Anthropic, Aug 2025](https://www.anthropic.com/news/detecting-countering-misuse-aug-2025); [Anthropic, Nov 2025](https://www.anthropic.com/news/disrupting-AI-espionage) |
| Today's practice is a slow, expensive pentest | A small-business web-app pentest usually costs about $5,000–$30,000; 43% of organizations test only once or twice a year | [Beagle Security pricing guide](https://beaglesecurity.com/blog/article/penetration-testing-cost.html); [Core Security 2024 Pen Testing Survey](https://www.coresecurity.com/resources/guides/2024-pen-testing-survey-report) |

**One documented case traced through today's workflow (CVE-2025-48757):**

1. *Build:* a small team generates and deploys an app with an AI app builder. The generated
   database access rules don't restrict who can read or write which rows.
2. *Release:* no security review happens. There's no specialist, and a pentest costs more
   than the release is worth to the team.
3. *Discovery:* an outside researcher finds it, not the team. They report finding it on
   2025-03-20, and the CVE was published on 2025-05-29, about 10 weeks later. During that
   time the apps' data was readable and writable by anyone. A scan found 10.3% of the apps
   it checked exposed.
4. **Delay:** weeks to months, and the team only hears about it if a researcher reports it
   first. **Cost:** a $5k–$30k pentest per release, or a breach. **Risk:** the app's whole
   database is exposed, and agent-driven attackers scan for exactly this class of flaw at scale.

**The same workflow with ARES**, on our recorded blind run against Ratesis, our
seeded-vulnerability app ([`RUN.md`](results/live/ratesis-blind-2026-12-05/RUN.md)):

- Red got only the URL and a class-scoped goal (authentication and authorization).
- In 20 minutes it reported 5 findings and confirmed 4 with executed requests. These
  include the same class as the CVE: broken access control (deleting another user's
  review, and a JWT `alg=none` bypass).
- Blue patched R-002, and Red re-attacked the patched build. The orchestrator
  review-selected the fix 56 minutes after the run started.
- R-003 and R-004 followed, each patch built on the last. ARES only opens a **draft** PR;
  a human merges it.

**Limits:**
- Most figures come from vendors that sell security products (Veracode, the pentest
  pricing guides), or from a third-party scan (the 10.3%). We cite them as published
  evidence of scale, not as exact rates.
- We did not survey real startups ourselves.
- The Ratesis comparison is one seeded app, not a fielded user's app.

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
- **When the user can accept a result, and when review is necessary:**

  | Status the user sees | What it means | What the user does |
  |---|---|---|
  | finding `confirmed` | An executed PoC produced an observable side effect | Act on it; it is real |
  | finding unconfirmed / `hold` | Red reported it without proof | Nothing is spent on it; re-test or ignore |
  | fix `verified` | The PoC and its variants fail on the patched build, and the checks pass (`strict_fix` / PoC replay) | Review the diff and merge |
  | fix `review_selected` | The orchestrator picked it after Red's re-attack, but no oracle has checked it | Re-test before merging; never treat it as proof |

  Why this threshold: a false fix ships a live vulnerability while looking safe, which is worse
  than no fix. So only an executed oracle can grant `verified`, and the contracts refuse any
  other path ([`tests/game/test_contracts.py`](tests/game/test_contracts.py)).

### 3. Agentic design (self-score: 5)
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
- **A traced decision that changed the outcome**
  ([RUN.md](results/live/ratesis-blind-2026-12-05/RUN.md) seq 19–24):
  - The orchestrator reviewed two findings from the same blind discovery. R-001, a SQLi that
    Red itself flagged as unconfirmed, got `ask_artex`, so its outcome was `hold`. Blue spent
    nothing on an unproven finding.
  - R-002 (JWT `alg=none`, with executed evidence) got `accept_for_blue` and was patched,
    built and re-attacked.
- **Why the boundary sits there:** the model proposes accept or hold. A deterministic
  grounding guard refuses any accept that doesn't cite a real evidence id
  (`tests/game/test_failure_modes.py::test_fabricated_evidence_id_is_held_not_accepted`).
  Only a human merges.
- **The boundary has a limit, too:** R-003's patch stopped on budget and was still
  review-selected (seq 42–56). So a review can never mark a fix verified; only the
  deterministic PoC replay can.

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
- **Pinned by commit, not by tag:** the confirmatory run is pinned by commit SHA. The
  launcher ran from a worktree detached at `0779685`
  ([CONFIRM_RUN_PROGRESS](labs/blue/CONFIRM_RUN_PROGRESS.md)), and the scorer and grader
  pins are in [`labs/blue/V2_PRECOMMIT.md`](labs/blue/V2_PRECOMMIT.md) ("Pin"). Amendment
  11.6 (commit `eb0f85e`) predates every outcome. The freeze tag `blue-eval-prereg-v1`
  named in EVALUATION.md was never pushed; the SHAs take its place.

### 5. Task completion (self-score: 4)
- **Blue, graded by deterministic oracles, not by an LLM:** junior tier,
  `ares-blue-v2-sweep` 13/13 vs `baseline-harness` 7/13; exact one-sided p = 0.0156;
  difference +0.462, 95% cluster-bootstrap CI [+0.231, +0.769]; one repetition per cell.
  Holm-adjusted secondary contrasts do not survive (smallest 0.2188). Source:
  CONFIRM_RUN_PROGRESS.
- **Red:** on OWASP Juice Shop (blind), our CAI byte-confirmed 17 vulnerabilities
  (27 discovered); ARTEX reported 14 (11 reproducible), none self-verified
  (red-agent-cai-vs-artex.md). ARTEX alone: crAPI 19 findings (BENCH-006).
- **Live loop:** 5 findings reported blind. R-001 (a possible SQLi) was flagged unconfirmed and held. R-002 (JWT alg=none), R-003 (cross-user review delete), R-004 (query injection in course search) and R-005 (account enumeration) were patched by Blue and review-selected, cumulatively (each fix on top of the last). The orchestrator then **opened a draft PR autonomously** — it wrote the PR body itself for R-002 — and **GitHub Actions CI passed** on it; R-003/R-004/R-005 shared the run's single head branch, so only one PR opened. No fix is claimed `verified`. Full record: [`results/live/ratesis-blind-2026-12-05/RUN.md`](results/live/ratesis-blind-2026-12-05/RUN.md); orchestrator-authored PR body: [`orchestrator-PR-R002.md`](results/live/ratesis-blind-2026-12-05/orchestrator-PR-R002.md).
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
- **What the user sees:**
  - After a dropped connection, the console reconnects and replays the journal. It ignores
    obsolete sockets instead of showing stale state (`tests/app/console.test.cjs`, "replay
    connection restores after disconnect and ignores obsolete sockets").
  - The overview keeps the claim strength recorded in the journal, so a `review_selected` fix
    isn't presented as verified (same file, "overview follows real handoffs, preserves claim strength, and clears on
    replay").
  - A bad request gets a clear, recoverable error: 400 for an unknown action, 409 when no
    driver is wired. Nothing runs.

### 7. Traces and diagnosis (self-score: 5)
- **Trace:** every run writes an intent/result journal with evidence hashes; the redacted
  live run is in `results/live/ratesis-blind-2026-12-05/`.
- **Fault located from traces, fixed, retested:**
  1. The Red engine hung for 26+ minutes on a dead socket, and a Windows-reserved
     `nul` file destroyed the trace on cleanup. Diagnosed from the session log, fixed with
     a stall watchdog, a per-request timeout and safe cleanup
     ([`docs/decisions/0024-red-engine-hang-and-cleanup-guards.md`](docs/decisions/0024-red-engine-hang-and-cleanup-guards.md);
     `tests/red/test_cai_sandbox.py::test_stall_watchdog_kills_when_log_stays_static`).
  2. The hinted discovery prompt: see "Where it fails" above.
- **What changed after the fixes (retested live):**
  - Before the ADR-0024 guards, two live runs hung, one for 26+ minutes. After them, all four
    Red runs in the blind run finished, at 117, 156, 116 and 80 steps, with no stall
    ([RUN.md](results/live/ratesis-blind-2026-12-05/RUN.md) seq 2, 31, 49, 66).
  - Before `5d6ff3d`, the prompt steered Red toward the JWT bypass and the IDOR (commit
    `e638486`). After it, Red found both from the URL alone, plus three more findings.

### 8. Operating constraint and cost (self-score: 5)
- **Constraints:** a dollar cap (spend ledger with reserve and settle), a token cap per run,
  and wall-clock time.
- **Measured and varied:** cost and wall time per run across three report tiers and
  sweep vs no-sweep (CONFIRM_RUN_PROGRESS results table). Total spend $8.07 of an
  $11.50 cap. Red: cost and time per tool and model (red-agent-cai-vs-artex.md).
- **Where it changes the recommendation:** `ares-blue-v2` without the sweep fixes 13/13 at
  junior with 0 limit stops at $0.0171 per run; the sweep costs about 3.5× more ($0.0592) for
  the same count (5 limit stops). So we recommend no sweep.
- **Live loop:** ~3.2M tokens recorded across the run (mostly Blue); wall time 89 min (see RUN.md).
  The live run's dollar cost was not measured.
- **Cost per successful fix, failed runs included** (each arm's total spend over all 13
  held-out runs ÷ its strict fixes; [CONFIRM_RUN_PROGRESS](labs/blue/CONFIRM_RUN_PROGRESS.md)
  results table):

  | arm | junior report | mid report | expert report |
  |---|---|---|---|
  | `baseline-harness` | $0.127 / 7 = **$0.0181** | $0.105 / 12 = $0.0088 | $0.118 / 12 = $0.0098 |
  | `ares-blue-v2` | $0.223 / 13 = **$0.0172** | $0.257 / 12 = $0.0214 | $0.269 / 13 = $0.0207 |
  | `ares-blue-v2-sweep` | $0.769 / 13 = $0.0592 | $0.763 / 13 = $0.0587 | $0.801 / 13 = $0.0616 |

- **Where cost changes the recommendation:**
  - With a weak (junior) vulnerability report, the baseline is cheapest per run ($0.0098),
    but it costs **more per successful fix** ($0.0181) than `ares-blue-v2` ($0.0172),
    because it fails 6 of 13. Use `ares-blue-v2`.
  - With a good (mid or expert) report, the baseline fixes 12 of 13 at about half the cost
    per fix. The simple baseline is enough there.
  - The sweep never pays for itself.
- **Limits:** one repetition per cell. The killed in-flight attempts reconciled in the
  ledger (deviation 5) are not in the per-arm totals.

### 9. Failure handling (self-score: 5)
- [`docs/FAILURE_MATRIX.md`](docs/FAILURE_MATRIX.md): each row has a trigger, the
  expected and actual behaviour, the fallback, what the user sees, and a test id.
- **Harder variation, mirroring the rubric's worked example** ("a repeat request leaves
  exactly one booking; the user can confirm its status"):
  1. The run crashes after the PR head was already pushed.
  2. A repeat run recovers and leaves **exactly one PR**, with no duplicate push
     (`tests/app/test_pull_requests.py::test_recovers_when_the_exact_head_was_already_pushed`).
  3. The user can check its status. CI status that can't be read shows as unknown, never as
     passed (`tests/live/test_ci_feedback.py::test_poller_unknown_on_bad_json`).
- **Safe recovery under a failing gate:** red CI goes back to Blue, then green. When Blue
  can't fix it, the run stops and leaves the PR as a draft; it never merges
  (`tests/live/test_finalize.py`).
- **Seen live:** R-003's Blue run stopped on budget (seq 42). The run carried on to R-004 and
  R-005 instead of crashing, and the partial patch stayed `review_selected`, not `verified`.

### 10. Security and human control (self-score: 4)
- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md): threats → controls → tests → residual risk.
- **Protected action:** acting on an out-of-scope host. It's refused before any engine runs
  (`tests/app/test_orchestrator_red_wiring.py::test_run_red_live_denies_out_of_scope_without_running_engine`),
  at the ARTEX boundary, and at the candidate URL (with rollback). Legitimate loopback
  targets proceed (`tests/test_scope_guard.py::test_allows_in_scope`).
- **Secrets:** publication is blocked on a secret-scan hit
  (`tests/game/test_publication.py::test_package_scans_for_secrets_and_blocks_a_leak`).

### 11. Error analysis and regression (self-score: 4)
- Failures grouped by consequence in the Failure Matrix. Agent mistakes (hinted-prompt
  dependence; Blue budget stops) are kept apart from infrastructure faults (hung socket,
  Windows `nul`, missing mail server for OTP signup) and grader faults (XBEN-053 grader
  repair, CONFIRM_RUN_PROGRESS deviation 5).
- Each fixed fault has a regression test (ids in the Failure Matrix).
- **Remaining failure frequency (measured):**
  - Blue, 13 held-out cases, one repetition: the baseline fails 6/13 at junior.
    `ares-blue-v2` fails 0/13 at junior, 1/13 at mid and 0/13 at expert. The sweep hits its
    token limit in 5/13 at junior.
  - Live blind run: Red flagged 1 of 5 findings unconfirmed (held). 1 of 4 completed Blue
    remediations stopped on budget (R-003). Red's re-attack on R-004's patched build found
    0 findings.
- **A likely cause tested on more cases:**
  - The hinted prompt was removed (`5d6ff3d`) and the run repeated blind. It still
    confirmed 4 findings.
  - The XBEN-053 grader repair was re-validated on three cases before any arm was scored:
    the reference passes, an empty fix fails, and a blocklist bad fix fails (deviation 5,
    `d049f5e`).
- **Known gap:** we have one blind live run, so the live failure rate is not measured over
  repetitions.

### 12. Engineering quality (self-score: 4)
- **Modules:** `app/` (server, console), `game/` (loop controller), `live/` (launcher and
  sandbox), `red/`, `eval/blue/`, `scope/`. Config is in env vars, `.env.example` and
  `configs/`.
- **A test catching a broken contract:** adding the `candidate` event changed the event
  contract, and `tests/app/test_events.py` failed until updated (commit `79acc3f`).
- **CI:** ruff, pytest core, node console tests, OpenSpec validation (53/53 green).
  Process: GitHub Projects, epics, stories and tasks, OpenSpec changes, ADRs.
- **Valid workflows still complete after a change:**
  - After merging the loop branch and #91 into this PR, the full `ci` job passed on
    [PR #93](https://github.com/DaniSalman/ARES/pull/93).
  - The end-to-end loop test still selects a candidate
    (`tests/game/test_driver.py::test_full_review_first_loop_selects_a_candidate`).
  - The live launcher still runs discovery and then the loop
    (`tests/live/test_launcher.py::test_build_live_session_runs_s0_discovery_then_the_loop`).

### 13. Reproducibility and report (self-score: 3)
- `make reproduce` (offline), the version SHA above, the inputs and configuration in the
  demo runbook, and results linked per claim.
- **Technical report:** [`docs/REPORT.md`](docs/REPORT.md).
- **What an independent reviewer can rerun offline:**
  - The main test: `make reproduce` (expected counts at the top of this guide).
  - A failure case:
    `pytest -q tests/game/test_failure_modes.py tests/app/test_pull_requests.py` covers
    fabricated evidence being held and the crash-then-repeat run leaving one PR.
- **Known gap:** Blue raw outputs are private, and the live run needs DeepSeek, Docker and
  the private app. A reviewer can check the live run only from its redacted journal.

---

## Engineering practices with demonstrated impact (for the engineering bonus)

Each practice below changed what we built or caught a real problem. Each item links to
the record that shows it. We list the practices that didn't work as well at the end.

### E1. Decisions are made from evidence, recorded, and revised when evidence changes

Every non-trivial choice is an ADR with decision points, every realistic alternative,
pros and cons, and the benchmark that informed it ([`docs/DECISION_PROCESS.md`](docs/DECISION_PROCESS.md),
log in [`docs/DECISIONS.md`](docs/DECISIONS.md), records in [`docs/decisions/`](docs/decisions/)).
The repository is also an Obsidian vault ([ADR-0004](docs/decisions/0004-decision-log-in-obsidian.md)),
so decisions, benchmarks and specs link to each other. An agent may recommend; only the
three maintainers ratify.

**Impact: the Red agent foundation changed four times, each time because of evidence.**

| When | Evidence | Decision | Record |
|---|---|---|---|
| 2026-10-26 | A research review found CAI archived, with an unpatched command-injection CVE (CVE-2026-25130, `cai-framework` ≤ 0.5.10) | Don't build on CAI as planned; evaluate the alternatives | [ADR-0001](docs/decisions/0001-red-agent-foundation.md) (proposed), [`docs/RESEARCH_FINDINGS.md`](docs/RESEARCH_FINDINGS.md) |
| November | — | Keep CAI's ideas but not its code; build a ReAct loop on the OpenAI Agents SDK; give Red a full shell inside an isolated container | [ADR-0013](docs/decisions/0013-inherit-cai-ideas.md), [ADR-0014](docs/decisions/0014-red-loop-substrate-sdk.md), [ADR-0005](docs/decisions/0005-tool-execution-model.md) |
| 2026-12-03/04 | ARTEX run blind: Juice Shop 14 findings, crAPI 19, course CTF `etta` missed the intended path | Try ARTEX as Red through an adapter; fork its worker prompt for the page-source miss (fork commit `d9ae251`, kept out of this repo for licence reasons) | [ADR-0022](docs/decisions/0022-artex-as-red-via-adapter.md), [BENCH-006](docs/benchmarks/BENCH-006-artex-red-agent-evaluation.md), [`artex-findings-export.md`](docs/benchmarks/artex-findings-export.md) |
| 2026-12-04 | Blind head-to-head on OWASP Juice Shop: our augmented CAI byte-confirmed 17 vulnerabilities; ARTEX self-verified 0 of its 14 findings (11 reproducible) | Ratify "our augmented CAI" behind the `RedEngine` interface, **pinned to the upstream archival snapshot (v1.1.5 @ `6dc7925`) instead of the vulnerable 0.5.10**, and run it in a hardened container | [ADR-0001](docs/decisions/0001-red-agent-foundation.md) (ratified), [`red-agent-cai-vs-artex.md`](docs/benchmarks/red-agent-cai-vs-artex.md) |
| 2026-12-05 | An interim stopgap ran the vulnerable 0.5.10 line | Superseded and removed once the ratified engine was wired into the loop | [ADR-0023](docs/decisions/0023-red-swap-to-sandboxed-cai.md) |

The CVE found on day one is the reason the final engine is version-pinned and
containerized. Tests enforce the container hardening:
`tests/red/test_cai_sandbox.py::test_argv_has_all_hardening_flags` and
`::test_argv_forbids_privileged_and_socket_and_host_mounts`.

### E2. Live traces drive fixes, and each fix gets a regression test

[ADR-0024](docs/decisions/0024-red-engine-hang-and-cleanup-guards.md): two live runs hung
(one for 26+ minutes on a dead socket), and a Windows-reserved `nul` file destroyed a
trace during cleanup. Both causes were confirmed from the session logs, not guessed. The fixes:
a stall watchdog, a per-request LLM timeout, and cleanup that tolerates reserved names. Each has a test
(`tests/red/test_cai_sandbox.py::test_stall_watchdog_kills_when_log_stays_static`,
`::test_safe_rmtree_removes_reserved_name_file`). The same discipline found that our discovery
prompt named the seeded flaws (commit `e638486`). We removed the hints and re-ran blind (see
"Where it fails").

### E3. A pre-registered evaluation that caught its own grader bug

The Blue study was registered before any outcome existed: hypotheses, arms, budget, the analysis,
and a held-out case register enforced by a test
([`tests/blue/test_heldout_isolation.py`](tests/blue/test_heldout_isolation.py)), with
amendments dated before results ([`docs/EVALUATION.md`](docs/EVALUATION.md) §7).
**Impact:** the XBEN-053 grader was found to score HTTP error bodies wrongly. It was repaired,
re-validated (reference passes, empty fails, blocklist bad-fix fails) and committed **before any
XBEN cell ran**, so every arm was scored by the same rule
([`labs/blue/CONFIRM_RUN_PROGRESS.md`](labs/blue/CONFIRM_RUN_PROGRESS.md), deviation 5; commit
`d049f5e`). Every deviation is listed, and spend is held to a reserve-and-settle ledger
($8.07 of an $11.50 cap; the cap was raised only on a maintainer's word).

### E4. Safety rules are enforced in code, not by convention

- **Scope:** an allowlist checked before any engine runs. The test asserts the deny event,
  that the engine never ran, and that no step or finding was emitted
  (`tests/app/test_orchestrator_red_wiring.py::test_run_red_live_denies_out_of_scope_without_running_engine`).
- **Honest labels:** "confirmed" needs executed evidence, and a review-selected patch can't be
  recorded as verified. Four status axes, enforced by
  [`src/ares/game/contracts.py`](src/ares/game/contracts.py) and
  [`tests/game/test_failure_modes.py`](tests/game/test_failure_modes.py).
- **Human authority:** ARES opens draft PRs only and never merges; publishing needs explicit
  authorization and passes a secret scan.

### E5. CI and specs as gates

- CI on every PR: ruff, the core pytest suite, the Node console tests, an advisory Blue/eval job,
  and OpenSpec validation (`openspec-validate`: 53 of 53 runs green).
- **Caught a real regression:** on PR #92, CI failed at install, because `pip` couldn't fetch the
  pinned `cai-framework` git ref. The fix (`1ae18b2`) made CAI an optional `red-live` extra, so
  the core install no longer depends on it. The full `ci` job (lint, core tests, console
  tests) then passed on the submission PR, [#93](https://github.com/DaniSalman/ARES/pull/93).
- **A test caught a broken contract:** adding the `candidate` event changed the console event
  contract, and `tests/app/test_events.py` failed until the contract was updated deliberately
  (commit `79acc3f`).
- **Specs first:** non-trivial features start as an OpenSpec change (proposal, design, spec
  deltas, tasks) in [`openspec/`](openspec/), for example `add-adversarial-repair-loop` and
  `add-v2-hotcold-core`.

### E6. Planning and traceability

A GitHub Project board holds 70 issues in a hierarchy (10 epics, 15 stories, 39 tasks, 1
spike), with area and priority labels. Issue templates for each level, a PR template, and
CODEOWNERS are in [`.github/`](.github/). Branches are named by area and type
(`red/task/…`, `tooling/story/…`).

### What didn't work as well (stated before you find it)

- The 8 merged PRs have **no recorded reviews**; review happened in chat and by agents, not on
  GitHub. Branch protection isn't available on our private free plan.
- The issue tracker lagged behind the work: most issues are still open although the work merged.
- Much development history (the Red v1 stack in #83, Red v2 on `red/v2`, the Blue spike) is on
  branches and was not merged because of conflicts. Its documents are on `main`; its code is
  linked as history.
- ADR-0019 and ADR-0024 are still **proposed**, not ratified.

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
