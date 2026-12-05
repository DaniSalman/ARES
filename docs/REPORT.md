# ARES: technical report (Application path)

ARES attacks a team's own authorized web app, proves each vulnerability with an executed
exploit, patches it, attacks the patched build again and hands a human a draft pull request.
This report summarizes the problem, the system, how we evaluated it, what we found and where
it falls short. [`GRADING.md`](../GRADING.md) maps the same evidence onto the 13 rubric criteria.

## 1. Problem and user

**User:** a 2–4 person team that builds and deploys a web app mostly with coding agents. It has
no security engineer and no budget for a pentest each release.

**Why now:**
- About a quarter of Y Combinator's Winter 2025 batch had codebases about 95% AI-generated.
- In Veracode's 2025 study, 45% of the coding tasks produced code with an OWASP Top 10 flaw.
- CVE-2025-48757 left apps built with an AI app builder with databases anyone could read or
  write. A scan found 10.3% of the 1,645 apps it checked exposed.
- Attackers now use coding agents as well. Anthropic reported one actor automating intrusion
  against 17 organizations, and a campaign in which AI did an estimated 80–90% of the work.
- The usual remedy, a $5k–$30k pentest once or twice a year, doesn't fit a team that ships
  every day.

Sources and a traced case are in GRADING.md, criterion 1.

**Task:** before each release, find what an attacker can actually exploit in the app, and get a
fix the team can review and merge.

## 2. System

Details: [`ARCHITECTURE.md`](ARCHITECTURE.md), [`API.md`](API.md),
[`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md).

1. **Red (discovery):** an augmented CAI agent ([ADR-0001](decisions/0001-red-agent-foundation.md),
   pinned to upstream v1.1.5, in a hardened container). It gets the target URL and a
   class-scoped goal only.
2. **Orchestrator review:** a model decides, for each finding, `accept_for_blue`, `ask`,
   `hold` or `decline`. A deterministic grounding guard refuses any accept that doesn't cite
   real evidence.
3. **Blue (repair):** writes a patch on a git candidate branch, with a token budget.
4. **Re-challenge:** the candidate is built in a loopback-only sandbox, and Red attacks it
   again.
5. **Selection and hand-off:** the orchestrator review-selects a candidate. ARES opens a
   **draft** PR and feeds GitHub CI results back to Blue. A human merges.

**Who decides what:**
- *The agent decides:* Red's next probe, the review of findings and patches, and Blue's patch.
- *The code enforces:* the scope allowlist (checked before any engine runs), the grounding
  guard, the controller ("the model proposes, the controller acts"), and a secret scan
  before publishing.
- *A human approves:* the Rules of Engagement, publish authorization, and the merge.

**Honest labels:** each item has four separate status axes. "Confirmed" needs an executed PoC
with an observable side effect. A fix is `verified` only through an executed oracle: Blue's
`strict_fix`, or the deterministic PoC replay
([`src/ares/game/poc_replay.py`](../src/ares/game/poc_replay.py)). A review alone gives only
`review_selected`.

## 3. Evaluation design

- **Blue: a pre-registered confirmatory study**
  ([`EVALUATION.md`](EVALUATION.md) §7, [`V2_PRECOMMIT.md`](../labs/blue/V2_PRECOMMIT.md)).
  - Five arms, including the single-loop `baseline-harness`, with the same model, budget and
    cases.
  - 13 held-out cases (6 container, 7 compose), protected from tuning by a register and an
    isolation test.
  - Three report-quality tiers (junior, mid, expert), one repetition per cell.
  - Scoring by deterministic oracles, not by an LLM.
  - Analysis fixed in advance; every deviation listed in
    [`CONFIRM_RUN_PROGRESS.md`](../labs/blue/CONFIRM_RUN_PROGRESS.md).
- **Red: blind head-to-heads** on OWASP Juice Shop and crAPI, our CAI against ARTEX
  ([`red-agent-cai-vs-artex.md`](benchmarks/red-agent-cai-vs-artex.md),
  [BENCH-006](benchmarks/BENCH-006-artex-red-agent-evaluation.md)). Confirmed and discovered
  findings are scored separately.
- **End to end: a blind live run** on Ratesis, our seeded-vulnerability app (private source,
  loopback only). Record: [`RUN.md`](../results/live/ratesis-blind-2026-12-05/RUN.md).

## 4. Results

| What | Result | Source |
|---|---|---|
| Blue, junior tier (primary) | `ares-blue-v2-sweep` 13/13 vs `baseline-harness` 7/13; exact one-sided p = 0.0156; difference +0.462, 95% CI [+0.231, +0.769]. Holm-adjusted secondary contrasts don't survive (smallest 0.2188) | CONFIRM_RUN_PROGRESS |
| Blue, mid / expert tiers | Baseline already at 12/13; no room to separate (ceiling) | same |
| Red, Juice Shop (blind) | Our CAI byte-confirmed 17 vulnerabilities (27 discovered). ARTEX reported 14 (11 reproducible), none self-verified | red-agent-cai-vs-artex.md |
| Live loop, Ratesis (blind) | 5 findings in 20 min (117 steps); 4 confirmed, 1 held as unconfirmed. R-002 to R-005 patched cumulatively and review-selected; the orchestrator opened a draft PR itself and GitHub CI passed on it. No fix claimed `verified` | RUN.md |

## 5. Cost and operating limits

- **Constraint:** a dollar cap with a reserve-and-settle ledger. The study spent $8.07 of an
  $11.50 cap; there is also a per-run token cap.
- **Cost per successful fix, failed runs included:**
  - With a junior report, the baseline costs $0.0181 per fix against $0.0172 for
    `ares-blue-v2`. The baseline is cheaper per run but fails 6/13.
  - With a mid or expert report, the baseline is about twice as cheap per fix.
  - The sweep variant costs about 3.5 times as much for the same count.
- **Recommendation:** use `ares-blue-v2` when the vulnerability report is weak, and the simple
  baseline when it's good.
- **Live run:** 3.2M tokens (mostly Blue) and 89 minutes of wall time. The dollar cost was
  not measured.

## 6. Failures and security

Details: [`FAILURE_MATRIX.md`](FAILURE_MATRIX.md) (each row has the expected and actual
behaviour, what the user sees and a test id) and [`THREAT_MODEL.md`](THREAT_MODEL.md).

- **Hinted prompt (caught in our own traces):** an earlier Red prompt named the target flaws
  (`e638486`). We removed the hints (`5d6ff3d`) and re-ran blind; Red still found them.
- **Hangs:** a dead socket hung a run for 26+ minutes, and a Windows-reserved file name
  destroyed a trace. We added a stall watchdog, timeouts and safe cleanup, each with a
  regression test ([ADR-0024](decisions/0024-red-engine-hang-and-cleanup-guards.md)). The
  four Red runs after that finished with no stall.
- **Blue budget stop:** R-003's patch stopped on budget and was still review-selected. This is
  why review never grants `verified`.
- **Crash after the PR was pushed:** a repeat run leaves exactly one PR.
- **Scope:** an out-of-scope target is refused before any engine runs, at the ARTEX boundary
  and at the candidate URL. Publishing is blocked on a secret-scan hit.

## 7. Limitations, and what would change the conclusion

- One repetition per cell. The Blue effect comes from the junior tier only, because the other
  tiers are at ceiling. A repeat that put the baseline near 13/13 at junior would remove the
  claim.
- One blind live run on one seeded app. Its fixes are `review_selected`, not verified by the
  PoC replay, which was added after the run.
- The Blue raw outputs and Ratesis are private, so the live run can be checked only from its
  redacted journal.
- The problem-scale figures in §1 are mostly vendor-published.

## 8. Reproduce

```bash
pip install -e ".[dev,app]"
make reproduce      # lint, the tests behind every claim, and the console tests; offline, no keys
```

The expected counts and the version are at the top of [`GRADING.md`](../GRADING.md).
