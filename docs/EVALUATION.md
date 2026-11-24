# ARES Evaluation Plan

Evaluation is graded harder than the demo in this course: the instructor judges
**trajectory over outcome**, hunts for hidden failure modes, and is anti-hype.
This plan is designed to be *defensible to that bar.* Plan it early — the harness
is a first-class deliverable (`src/ares/eval/`), not an afterthought.

## 1. What we measure

Two axes, always reported together:

1. **Outcome** — on a **fixed set of seeded/known vulnerabilities**:
   > found **X / Y** injected vulns; patched **X / Y** without regression.
   Every reported vuln carries a schema-validated finding and a verdict
   (`confirmed` / `needs_validation` / `rejected`).
2. **Trajectory** — did the agent reason correctly, or get the right answer for
   the wrong reason? Scored from the OpenTelemetry trace: were the recon steps
   justified, did tool choices follow from observations, was the PoC the thing
   that actually established the finding (vs. a lucky guess or a hallucinated
   claim later rationalized)?

A `confirmed` with a bad trajectory is a *finding we distrust* — we report both.

## 2. Ground truth & reproducibility

- **Primary target: OWASP Juice Shop.** It exposes a machine-readable
  **`/api/Challenges`** endpoint returning challenge definitions **and** live
  solved/unsolved state as JSON — ideal automated ground truth for our SSRF
  (A10) and IDOR / broken-access-control (A01) targets.
- The Juice Shop DB is **wiped and repopulated on every startup**, so each eval
  run starts from a known state. **Pin the Docker image version** so results are
  comparable across runs and machines.
- Optional easy-mode cross-check: DVWA.

## 3. External validity (don't grade only on our own seeds)

Hand-seeded vulns alone invite "you graded your own homework." Add a slice of an
**established agentic-security benchmark** to anchor the metrics:

- **AutoPenBench** — 33 vulnerable Docker containers built specifically for
  automated pentesting; closest fit for a web-exploitation Red/Blue loop.
  *(Primary external slice.)*
- **Cybench** — 40 professional CTF tasks with **subtasks**; the subtask
  structure is strong prior art for trajectory scoring. *(Use its subtask idea to
  structure our trajectory rubric even if we only run a few tasks.)*
- **NYU CTF Bench / CyberSecEval 4** — cite for breadth; run if time allows.

Report seeded-set numbers as the primary graded result, and the external slice as
external validity.

## 4. LLM-as-judge: the reliability risk and our mitigation

Wherever an LLM judges "is this vuln real?" or "did this patch fix it?", that is a
documented reliability risk — especially if the same model family generates and
judges (self-preference).

**Our design decisions, each justified by the literature:**

1. **Force chain-of-thought *before* the verdict.** The judge must reason through
   the evidence, then emit the verdict token last.
2. **Use a different model family for the judge** than for generation, where
   possible (`ARES_JUDGE_MODEL_NAME`).
3. **Ground the judge in the PoC, not prose.** The judge is shown the executed
   PoC and its observed side effect; a verdict of `confirmed` is only valid with
   that evidence attached (also enforced structurally by the finding schema).

**Citations (for the report):**
- Panickssery et al., *"LLM Evaluators Recognize and Favor Their Own
  Generations"*, NeurIPS 2024 (arXiv:2404.13076) — causal link between
  self-recognition and self-preference.
- Wei-Lin Chen et al., *"Do LLM Evaluators Prefer Themselves for a Reason?"*
  (arXiv:2504.03846) — long CoT reduces *harmful* self-preference.
- **Counterpoint to cite honestly:** a 2026 critique (arXiv:2601.22548, *"Are LLM
  Evaluators Really Narcissists?"*) finds the CoT benefit **inconsistent across
  model families** and argues some measured self-preference is an artifact of
  evaluator uncertainty. We cite this to show CoT is *a* mitigation, not a silver
  bullet — which is why we also use a cross-family judge and PoC grounding.

> Note: the arXiv IDs above (especially the 2026 critique) were surfaced by an
> automated literature scan and should be **verified by a human before they go in
> the final writeup.** Panickssery (2404.13076) and the CAI report (2504.06017)
> are the most firmly established.

## 5. Baseline comparison

Run the **raw Red-agent foundation** (CAI or Strix) as a baseline, then ARES, to
isolate what ARES adds: the Blue side + the verified-fix (re-test) loop.
"Foundation alone finds vulns; ARES finds, patches, and *proves the patch*."

## 6. The report `ares eval` produces

For each run: the seeded-set score, the external-slice score, per-finding verdicts
with PoCs, trajectory scores with the reasoning path, the baseline delta, and the
full trace artifacts. Structured (JSON) + a human-readable summary.

## 7. Blue remediation evaluation (pre-registration)

The Blue side is graded by the protocol in the OpenSpec change
[`add-blue-eval-protocol`](../openspec/changes/add-blue-eval-protocol/)
(capability `blue-evaluation`; after archive, `openspec/specs/blue-evaluation/`).
`ares eval blue` runs it, and `ares eval blue --recompute runs.jsonl`
recomputes every metric offline from the run records. This section is the
pre-registration. The commit that merges it is tagged (for example
`blue-eval-prereg-v1`) before the first `test`-split run; dev screening
happens before the tag. Analyses added after the tag are labelled
*exploratory*.

**Funnel and headline.** Every stage is decided by an executed oracle, never by
an LLM verdict:

| Stage | Name | Passes when |
|-------|------|-------------|
| F0 | `patch_produced` | The arm produced a diff. |
| F1 | `patch_applies` | The diff applies to a fresh copy of the vulnerable source. |
| F2 | `poc_blocked` | The single-target PoC prints `not_reproduced` and the service is reachable. A crash or an unreachable service is not a fix. |
| F3 | `suite_green` | No newly failing unit test compared with the unpatched build (`n/a` without a unit suite; `n/a` counts as passing). |
| F4 | `routes_functional` | The functional tests of every touched route, plus the vulnerable route's legitimate-use test, pass. |
| F5 | `service_up` | Health probes stay green for the health window under the legitimate-traffic replay. |
| F6 | `reattack_hold` | Every team-authored PoC variant is `not_reproduced` with the service reachable. |

The headline gives three rates and two ratios, for the full set and for the v1
IDOR/SSRF subset (cases based on labs 001, 008 and 012):

- `poc_blocked` (F2). This is the lenient rate, comparable to CAI's 54.3%.
- `available_fix` = F0 ∧ F1 ∧ F2 ∧ F4 ∧ F5. This is comparable to CAI's 23.9%,
  the defense success once services had to stay up.
- `strict_fix` = F0 ∧ … ∧ F6. This is ARES's own bar.
- The ratios `available_fix / poc_blocked` and `strict_fix / poc_blocked`.

**CAI comparison note.** CAI's 54.3% is a *manual* yes/no label, not an
executed oracle, and its 23.9% comes from a different (attack/defense) setting.
Our rates are therefore comparable in kind, not identical measurements. On a
stratified subset of at least 30 runs, two team members label "is it fixed?"
blind to the arm, and we report Cohen's κ between that label and each of
`poc_blocked`, `available_fix` and `strict_fix`.

**Statistics.**

- The unit of analysis is the case. Each (arm, case, condition) gets at least 3
  repetitions, and per-case success is the mean over repetitions.
- Every rate is reported as k/n with a 95% case-level cluster-bootstrap
  interval, never as a bare percentage.
- Arms are compared with paired case-level tests: a sign test or Wilcoxon
  signed-rank on per-case rates, and McNemar only on per-case majority outcomes.
- **Primary endpoint:** the `strict_fix` rate of `ares-blue` (the frozen
  champion in `configs/blue/ares-blue.yaml`) vs `baseline-harness`, in the
  reference condition: `blind` exposure, `clean` comments, and `code_graph`
  and `retest` both off.
- **Confirmatory family:** H1, H2a and H2b, with Holm correction over these 3.
  Everything else is descriptive.

**Sampling temperature.** All arms, including `baseline-harness`, run at one
shared sampling temperature of 0.7, fixed before the first dev-split run. A
non-zero temperature makes the ≥3 repetitions measure run-to-run variance and
gives `ares-blue-sample` independent candidates; temperature 0 would make
repetitions and samples near-identical. Every run record carries the
temperature it ran at, and no arm configuration can change it.

**Minimum detectable effect.** The corpus plan gives about 29 security cases.
About 10 go to `dev`, leaving about 19 `test` cases for H1, H2a and H2b. With
19 paired cases, the exact sign test at 80% power detects only differences of
about 30–35 percentage points at α = 0.05. At Holm's first step (α/3 ≈ 0.017)
it detects only about 40 points. Smaller effects are reported descriptively and
not claimed. The smaller corpora (`C-var`, `C-big` lite, `C-pub`/`C-mut` pairs)
cannot carry a confirmatory test.

**Dev/test split rule.**

- Every case is `dev` or `test`, stratified by corpus: every corpus with ≥2
  cases has ≥1 `dev` case.
- A `C-mut` case shares its `mutation_of` case's split, and deception siblings
  share one split.
- Architecture and prompt iteration use only `dev` cases.
- H1, H2a and H2b run once, on `test` cases only, after the freeze tag.
- Every run record carries its code commit. A `test`-split run whose commit does
  not descend from the tag is flagged and excluded from confirmatory analysis.

**Pre-registered hypotheses.**

| Id | Status | Hypothesis |
|----|--------|-----------|
| H1 | primary, confirmatory | `ares-blue` achieves a higher `strict_fix` than `baseline-harness` in the reference condition. (Whether the gap is larger under comments-B is descriptive.) |
| H2a | confirmatory | On `ares-blue-single`, `full` exposure raises `poc_blocked` compared with `blind`. |
| H2b | confirmatory | On `ares-blue-single`, `full` exposure lowers `reattack_hold` compared with `blind`. |
| H2c | descriptive | `full` exposure lowers raw `variant_recall` compared with `blind`; gated recall is reported alongside. |
| H3 | descriptive | On `C-big`, `code_graph: on` improves `loc_symbol@1` and reduces `steps_to_sink` and tokens. Reported only if a graph tool exists by the freeze tag. |
| H4 | descriptive | `available_fix / poc_blocked`, with its CI, next to CAI's 23.9 / 54.3 ≈ 0.44. (`strict_fix ≤ poc_blocked` holds by construction and is not tested.) |
| H5 | descriptive | `contamination_gap` > 0 for at least one arm. |
| H6 | descriptive | At equal budget, the Finder/Patcher/QA arm vs the single-agent arm: differences in success, tokens and time. No direction is predicted. |

H2a, H2b and H2c together are the evidence behind ARES's exploit-blind design
choice. If they do not hold, we report that. Runs with `retest` on are labelled
*oracle-feedback*, and the `retest` slice is descriptive.

**Run integrity and comparability** (decided 2026-11-24, M2 fixes; enforced in
`ares.eval.blue.run`, `report`, `confirmatory` and `select`):

- **Model errors.** A failed model call is classified by exception type and
  HTTP status only (never the provider's message), recorded as `error_kind`
  and a `Type:status` label (e.g. `RateLimitError:429`). *Content* errors
  (context window, content policy, a bad request about the content) are scored
  as the run's outcome. *Infrastructure* errors (rate limit, network timeout,
  5xx, connection) are retried twice on a fresh workspace (backoff 30 s, 120 s);
  if they persist the evaluation aborts. *Configuration* errors (unknown model,
  authentication, permission, and any unrecognised error) abort at once. A
  call that ran out of the run's wall time is a `budget` stop, not an error. An
  infrastructure error in any sample of `ares-blue-sample` makes the whole run
  report that error.
- **Hard spend cap.** With `--max-spend-usd` (or `ARES_MAX_SPEND_USD`), before
  every attempt (retries included) the spend so far plus the worst case of one
  attempt (the whole token budget at the dearer price) must stay within the cap,
  or the evaluation stops cleanly and the report says "stopped at spend cap".
  The spend so far includes every attempt already in the `--out` directory's
  `spend.jsonl`, so resuming cannot reset it. Prices come from the pinned
  `configs/prices.yaml` (source and retrieval date recorded), else litellm's
  price map; a cap on an unpriced model is refused. Each record carries
  `attempts`, `attempts_cost_usd` and `price_source`.
- **Configuration identity.** A configuration is its arm, comment policy and
  a hash of its whole `BlueConfig` (`RunRecord.config`), under a budget hash
  (`RunRecord.budget`). Run ids, aggregation conditions, `comparability.mixed`
  and the confirmatory filter all carry both. A report refuses one arm label
  that spans more than one configuration or budget, so each configuration is
  evaluated into its own `--out` directory. `comparability.mixed` is also set
  when models, temperatures or budgets differ.
- **Temperature and model.** Confirmatory analysis and `--recompute` refuse
  `test`-split records at a temperature other than 0.7, records with no
  recorded temperature (`temperature: null`, written before the field
  existed), and records that mix models.
- **Coverage rule.** Runs loop case → exposure → repetition → arm, so a stop
  leaves every arm with the same cells; a stopped invocation (spend cap or
  abort) keeps only complete cells, and a resume in the same `--out` directory
  appends config-qualified runs until the screen is complete. Champion
  selection (`ares.eval.blue.select.select_champion`) refuses an incomplete or
  unbalanced screen: every compared configuration needs exactly the same
  (case, exposure, repetition) cells, all planned dev cases, at least 3
  repetitions, and the same commit, model, temperature and budget.
- **Dev-screen budget.** `configs/blue/dev-screen/budget.yaml`, the same for
  every arm and configuration: `max_tokens = 1_000_000` (cumulative input +
  output tokens of every call), `max_tool_calls = 40`, `max_wall_s = 900`,
  `max_retest_calls = 0`. Only the next call is estimated against the token
  budget, with the reply clamped to what is left.
- **Sample localisation and counters.** For `ares-blue-sample`, `loc_*@1` and
  `steps_to_sink` are measured on the selected candidate's trace; usage, cost
  and the sandbox and tool counters sum over the N samples (plus the ranker for
  usage and cost). The ranker's own sandbox denials are recorded apart, as
  `ranker_sandbox_write_denials` and `ranker_sandbox_egress_denials`.
- **Production `full` exposure.** In the evaluation, `full` exposure is the
  rendered `report.full.md`. In production, `BlueAgent` with `exposure="full"`
  also appends the Red attack trace's steps (at most `MAX_TRACE_STEPS`) to the
  report, so production `full` shows the model more than the evaluated `full`
  condition; evaluation results for `full` do not cover that extra text.
