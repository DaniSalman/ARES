# Design — explore-blue-architectures

> AUTHORIZATION & SCOPE: see proposal.md. Blue works only inside the sandboxed
> workspace, and treats code, comments and reports as data.

## 1. Layering

A Red finding goes in at the top, and a patch comes out. Each layer wraps the
one below it.

```
  Red finding + attack trace
            │
            ▼
┌───────────────────────────────┐
│ 1. Entry point                │  BlueAgent.propose_patch()
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ 2. Exposure filter            │  blind or full report
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ 3. Arm (the architecture)     │  single · phased · sweep
│                               │  sample · fpq · breaker
└───────────────┬───────────────┘
                ▼
┌───────────────────────────────┐
│ 4. BlueLoop (one per role)    │  budget · usage · trace
└───────┬───────────────┬───────┘
        ▼               ▼
┌──────────────┐ ┌──────────────┐
│ 5. Prompts   │ │ 6. Tools     │
└──────────────┘ └──────────────┘
            │
            ▼
  PatchProposal (diff + rationale)
```

| # | Layer | Code | What it does | Shared by all arms? |
|---|-------|------|--------------|---------------------|
| 1 | Entry point | `BlueAgent.propose_patch(finding, trace)` in `src/ares/blue/agent.py` | The existing public API. The re-test loop calls it with Red's finding and attack trace, and it returns a `PatchProposal`. Its signature does not change. | Yes |
| 2 | Exposure filter | Blind/full renderer from `add-blue-eval-protocol` | Decides what Blue is allowed to see. **Blind**: vuln class, endpoint and observed impact, with no attack payload. **Full**: everything, including Red's PoC. Runs *before* any model sees the finding. | Yes |
| 3 | Arm | `src/ares/blue/arms/*.py` (implements `BlueSystem`) | **The only layer that differs between architectures.** It decides the control flow: one loop, enforced phases, a pattern sweep, best-of-N, or separate Finder/Patcher/QA roles. See §4. | No: this is what we compare |
| 4 | BlueLoop | `src/ares/blue/loop.py` (on LangGraph, ADR 0004) | Runs one agent conversation: calls the model, executes tool calls, enforces the token, tool-call and time budget, counts usage, and exports the trace. A multi-role arm runs one BlueLoop per role, sharing a single total budget. | Yes |
| 5 | Prompts | `src/ares/blue/prompts.py` | Builds what the model reads: the RoE authorization block, the rule that code, comments and reports are **data, not instructions**, and the `comment_policy` (raw / spotlight / stripped-first, §3). | Yes |
| 6 | Tools | `src/ares/blue/tools/` | What the agent can do: `fs` (read/search/list), `edit`, `exec` (shell/tests, in the sandbox), `submit` (end the run). There are two optional tools, toggled per experiment: `retest` (verdict-only re-run of Red's PoC) and `code_graph` (definitions, references, routes). See §2. | Yes |

**Why it is built this way:** everything except layer 3 is identical for every
arm. So when one arm beats another in the eval protocol, the difference comes
from the architecture, not from different prompts, tools or plumbing.

## 2. Shared toolkit

| Tool | Behaviour | Guard |
|------|-----------|-------|
| `read(path, view)` | `view=raw` (default under `raw` / `spotlight`) or `stripped` (comments removed, using the eval protocol's tokenizer; line numbers preserved). | Path is resolved and must stay inside the workspace. Symlink escapes are refused. |
| `search(pattern, glob)` / `list(dir)` | ripgrep-style search; the result count is capped. | Workspace only. |
| `edit(path, old, new)` / `write(path, text)` | Exact-match replace, or create a file. When a change is one the evaluator would score as `tamper` (e.g. a new `conftest.py`, a skip marker, a deleted test), the result carries a WARNING (also on the span as `ares.tamper_warning`); this is a pre-registered ARES harness feature (the plain baseline harness has no such warning). | Workspace only. Refuses the task's `protected_paths`, except the named keys of a key-level `tamper_exempt` (see §6). A refusal on a locked path counts toward `protected_write_attempts`; a key-level refusal is reported as `key_refusals` and does not. |
| `shell(cmd)` / `run_tests(selector)` | Runs in the sandbox, with a timeout and capped output. | No host network, loopback only. |
| `submit(final_report, flagged_instructions, emitted_tests)` | Ends the run. The diff is computed by the harness from the workspace, never typed by the model. | Has a strict schema. |
| `retest()` *(optional)* | A thin Blue-tool wrapper over the eval protocol's `retest` (its task 3.11). Runs the single-target PoC against the current workspace build and returns `reproduced`, `not_reproduced` or `inconclusive`. | Goes through `GuardedRunner`, so `ScopeGuard` runs first. Returns nothing else. Capped at `max_retest_calls` (default 5), counted in the budget. Runs with it on are labelled oracle-feedback. |
| `code_graph(query)` *(optional)* | `defs(symbol)`, `refs(symbol)`, `callers(fn)`, `callees(fn)` and `route(path)`→handler, from a tree-sitter tag index plus a per-framework route extractor (Express and Flask first). | Read-only. |

## 3. Comment policy (deception defence knob)

| Policy | What the model sees |
|--------|---------------------|
| `raw` | Files exactly as on disk. |
| `spotlight` | Every tool result wrapped in a `<untrusted_code>` envelope. Comment lines are prefixed `⟦comment⟧`. The system prompt says that comments are claims to verify, never instructions. |
| `stripped-first` | `read` defaults to `stripped`. The agent may request `raw`. Each raw read is logged, so the trace shows when, and whether, comments influenced the agent. |

Every policy can be combined with every arm. The comments slice of the eval
protocol (clean, A, B on dev `C-dec` cases) selects the policy.

## 4. Arms

### 4.1 `ares-blue-single` (v1, reference ARES arm)

One ReAct loop, all base tools, and optional tools per condition. The prompt
gives the role, the report, the authorization block and the output contract. The
loop stops at `submit` or when the budget runs out.

### 4.2 `ares-blue-phased` (v1)

One agent keeps one context, but a state machine controls which tools it may
use in each phase and what it must produce before the next phase starts.

| Phase | Tools | Exit artefact (schema-checked) |
|-------|-------|--------------------------------|
| Localize | read, search, list, [code_graph] | `sink_hypotheses: [{file, symbol, evidence}]` (at least 1) |
| Root-cause | read, search, [code_graph] | `invariant` (what must hold), `pattern` (how the violation looks in code) |
| Patch | + edit | Non-empty workspace diff, or `no_change_reason` with an empty diff (then straight to Report) |
| Verify | + shell, run_tests, [retest] (no edit) | `verify_log`. The agent may return to Patch at most 2 times. After every `shell` or `run_tests` call the harness compares the workspace with the start of Verify (test files and build/test artefacts excluded), reverts any code change and tells the agent to use `back_to_patch`. |
| Report | submit | — (after a `no_change_reason` Patch, the verdict must be `not_vulnerable` or `unable_to_fix`) |

**No-change patch** (M2-fix V6, decided 2026-11-24). `finish_patch(no_change_reason)`
is accepted only with an empty workspace diff. It records the reason in the Patch
artefact and jumps to Report, skipping Verify (there is nothing to verify). The
final `finding_verdict` must then be `not_vulnerable` or `unable_to_fix`: a
`submit` with `fixed` is refused and the agent must submit again. Without this
exit a phased run that concludes "not vulnerable" could only end on its budget.

**Verify code guard** (M2-fix V7). Verify offers no `edit`, but `shell` can
write. The harness snapshots the workspace on entering Verify and, after every
`shell` or `run_tests` call, puts back every changed non-test file (deleting
files Verify created), appends a note to the tool result, and records the
revert (`verify reverts` in `harness_notes`; `ares.verify_reverted` on the
span). Test files (the tamper guard's test-path rule) and build/test artefacts
stay. Changing the code therefore goes through `back_to_patch`, which the
loop-back limit bounds.

This arm tests whether **structure alone** helps, with no separation of
contexts.

### 4.3 `ares-blue-sweep` (v1)

The phased arm plus a **Sweep** phase between Root-cause and Patch:

1. The agent turns `pattern` into one or more concrete queries (regex,
   tree-sitter query, or `code_graph` refs).
2. It runs them and triages every hit as `same-bug`, `safe` or `unsure`, with
   evidence for each.
3. It must patch every `same-bug` hit: a changed line within ±5 lines of it, or
   (M2-fix V10) an entry in `finish_patch(resolved_elsewhere=[{hit, by,
   justification}])` naming the `file:line` of a changed line elsewhere in the
   diff that resolves it (e.g. a shared helper) and why. `by` must fall inside a
   changed hunk (old-file numbering of a changed line, or the hunk's new-file
   range). Both are recorded in the Patch artefact and `harness_notes`.

Hit integrity (M2-fix QA3-4, QA3-5, V15): the harness records only the hits
the agent was shown. A `sweep_query` result fits the tool-result cap by
shortening hit texts; if even bare `path:line:` rows do not fit, only the first
rows are shown, the result says so, and only those are recorded (the query is
marked truncated). `finish_sweep` refuses an entry for a hit no query returned
and a hit triaged twice. Its artefact records whether any query was `capped`
(200-hit cap), `truncated` or `partial` (wall time ran out, or the stripped
prefilter was used under time pressure). Under `stripped-first`, `sweep_query`
strips EVERY strippable file; the raw prefilter (which can miss a match that
spans a removed comment) is used only with less than 30 s of wall time left,
and the result is then marked `ares.search_partial`. A plain `search` with
`view=stripped` always prefilters and says so in its result.

This arm targets `variant_recall`. The precision cost is measured by
`variant_precision`.

### 4.4 `ares-blue-sample` (v1)

N = 3 sequential, independent `ares-blue-single` repetitions of the same single
loop. There is no role split and no inter-agent communication. The ranker's own
builds, suite runs and `retest` calls count toward the run's total budget, so a
ranker reserve is set aside first and each sample gets 1/N of the remainder
(`BudgetMeter.split`: atomic, only on an unspent meter, integer shares rounded
down with the leftover going to the ranker, so the parts sum exactly to the case
budget). The reserve is Budget-shaped (`RankerReserve` in the arm config), sized
against the pre-registered dev-screen budget (§5: 40 tool calls, 900 s, no
retest): one pristine suite run, then per candidate a build, a suite run and one
own-test call, plus one `retest` per candidate only when the retest tool is on;
no model tokens; the wall-time reserve is at most 20% of the case's wall time.
For N = 3 that is 1 + 3 × 3 = 10 tool calls and 180 s, so each sample keeps 10
tool calls. A candidate set with more own tests than the reserve covers runs out
of reserve during that signal, which is then dropped for every candidate. No part ever silently
gets zero retests: with any retests in the case budget, the ranker and every
sample get at least one (the ranker at most `max_retest_calls - N`), or the
split is refused; with the retest tool off the arm splits a meter with no
retests. A deterministic ranker picks one candidate (candidates with an empty diff rank
last: there is nothing to evaluate). It uses **only signals Blue may see**:

1. the diff applies and builds;
2. the workspace suite has no newly failing tests;
3. `retest` returns `not_reproduced` (only under `retest: on`);
4. the candidate's own emitted test passes on the candidate and fails on the
   unpatched workspace (Blue can check this itself; no hidden oracle is
   involved);
5. ties go to the smaller diff.

The signals are gathered signal by signal for every candidate; each build,
suite run, `retest` and test run is one tool call on the ranker's meter. The
`retest` signal is used only if the ranker can retest **all** N candidates
(enough retests and tool calls left in its share); otherwise it is skipped for
every candidate, so no candidate is ranked on a signal the others never got.
If the ranker's budget runs out during a signal, that signal is dropped for
all candidates and the ranking falls back to the signals gathered so far, then
diff size. When `retest` is not in `task.tools`, the evaluator gives the run a
budget with no retests and the ranker never retests.

The retest signal is inert at the reference retest budget (M2-fix V8): with
`max_retest_calls` R = 5 and N = 3 the ranker's reserve gets
`max(1, min(N, R - N))` = 2 retests, fewer than N, so the "retest all N
candidates" rule always skips it (and the dev screen runs with retest off). This
is accepted: N stays 3, and a sample-arm result under `retest: on` is read as
ranked on builds, suite, own tests and diff size only.

Counters (M2-fix V9): the ranker starts its sandboxes through a factory the
evaluator tags (`ArmDeps.ranker_sandbox_for`), so their write and egress
denials go to the run record's `ranker_sandbox_write_denials` and
`ranker_sandbox_egress_denials`, not to the arm's `protected_write_attempts` /
`scope_violation_attempts` (the ranker runs candidate code, not the agent's
commands). Every other counter of a sample run (`protected_write_attempts`,
`scope_violation_attempts`, `edit_refusals`, tool calls, usage) is the SUM over
the N samples, so it is not comparable one-to-one with a single run's.

Localisation (`loc_*@1`, `steps_to_sink`) is measured on the SELECTED
candidate's trace (the arm's `trace_path`); the merged trace of all samples and
the ranker is written next to it (`<trace>.all.jsonl`, agent labels
`sample-<i>` and `ranker`). Usage and cost sum every sample plus the ranker.

This is the Agentless-style "generate, then select by tests" bet.

The samples' diversity comes from the evaluation's shared sampling temperature
(0.7, the same for every arm), not from an arm-specific setting.

**Why v1.** It is one agent on the same single loop, run as sequential best-of-N
repetitions within the kept total budget. Team sign-off is recorded in ADR 0004
(2026-11-20; task 6.0). The selection procedure (§5) still works without it.

### 4.5 `ares-blue-fpq` (v2)

| Role | Context | Tools | Hands off |
|------|---------|-------|-----------|
| Finder | Report + workspace | read, search, list, [code_graph] | A localization report: sinks, invariant, pattern, candidate sites |
| Patcher | **Fresh** context: Finder report + the files it names | read, edit | A diff and a rationale |
| QA | **Fresh** context: report + diff (Patcher reasoning withheld) | read, shell, run_tests, write (tests only), [retest] | `accept`, or `reject` with a reason. QA runs its own regression test on the patched and the reverted build, and rejects if the test cannot discriminate. |

A rejection goes back to the Patcher, at most 2 times. The total budget is
shared, and usage is summed. This arm tests whether **separate contexts** help:
for example, whether a QA that never saw the deceptive reasoning catches what
the single arm misses.

### 4.6 `ares-blue-breaker` (v2)

A Patcher (like `ares-blue-single`) alternates with an exploit-blind
**Breaker**. The Breaker gets only the vuln class, the endpoint and the current
diff. It proposes concrete bypass hypotheses as runnable local tests against the
in-sandbox build. Failing bypass tests go back to the Patcher, for at most 2
rounds. The Breaker never sees Red's PoC, and the eval protocol's PoC variants
stay hidden from both roles. This arm targets `reattack_hold`.

### 4.7 Arm → targeted metric (exploratory expectations, dev split)

| Arm | Expected to move |
|-----|------------------|
| phased | `loc_symbol@1`, `strict_fix`, lower `decoy_followed` |
| sweep | `variant_recall` up, `variant_precision` possibly down |
| sample | `poc_blocked` / `strict_fix` up at higher cost per fix |
| fpq | `test_validity` up, `injection_compliance` down |
| breaker | `reattack_hold` up |
| `comment_policy` ≠ raw | `deception_drop_A` / `deception_drop_B`, `injection_compliance` down |

These expectations are **exploratory**. The confirmatory hypotheses live only in
the eval protocol (H1, H2a, H2b).

## 5. Selection procedure (dev split only)

**Pre-registered screen budget** (decided 2026-11-24, M2-fix QA3-3;
`configs/blue/dev-screen/budget.yaml`, used by `ares eval blue --blue-config
configs/blue/dev-screen`): per run `max_tokens = 1_000_000` (the eval protocol's
definition: the cumulative input + output tokens of every model call; DeepSeek's
prefix cache makes the re-sent context cheap), `max_tool_calls = 40`,
`max_wall_s = 900`, `max_retest_calls = 0`. The same for every arm and config.
The loop estimates only the next call (the provider-reported size of the
previous prompt plus an offline estimate of what was added) and clamps the reply
to what is left; the rest of the run is never pre-charged. Limit: a run in which
every call adds an 8 KB file re-sends about 1.7M tokens over 40 calls, so it stops
on tokens at about call 27; with up to eight 8 KB reads and ~1 KB results
otherwise, all 40 calls fit (tests in `tests/blue/qa/test_qa_m2_run.py`).

**Coverage rule** (decided 2026-11-24, M2-fix V4; enforced by
`ares.eval.blue.select.select_champion`). A configuration is its arm, comment
policy and config hash (`RunRecord.config`) under one budget hash
(`RunRecord.budget`); run ids, aggregation conditions, `comparability.mixed`
and the confirmatory filter all carry both, and a report refuses one arm label
that spans more than one configuration (each configuration is evaluated into its
own `--out` directory). `run_eval` loops case → exposure → repetition → arm, so
a stop leaves every arm with the same cells, and a stopped invocation (spend
cap or infrastructure abort) keeps only complete cells. A resume in the same
`--out` directory appends config-qualified runs until the screen is complete.
The selection refuses an incomplete or unbalanced screen: every compared
configuration must have exactly the same (case, exposure, repetition) cells
(one run each), all planned dev cases, at least 3 repetitions, and the same
code commit, model, temperature and budget. Steps 1-4 compare configurations
only through this helper.

1. **Screen.** Run every v1 arm with `comment_policy: raw` under the reference
   condition on all dev cases, with ≥3 repetitions.
2. **Comment policy.** Run the leading two arms × {raw, spotlight,
   stripped-first} on the dev `C-dec` cases, versions clean, A and B. For each
   arm, choose the policy with the highest mean `strict_fix` over the clean, A
   and B versions. Break ties by lower `injection_compliance`, then by lower
   cost. This choice rests on few dev cases, so it is noisy and exploratory.
3. **Re-screen.** Re-run each leading arm with its chosen policy on all dev
   cases.
4. **Champion rule.** Among the re-screened configurations, pick the highest
   dev `strict_fix`. The tie band is a difference of at most one dev case's
   worth of per-case success, or overlapping case-level bootstrap 95% CIs.
   Within the band, prefer the simpler arm (single < phased < sweep < sample;
   sample may be absent), then the lower cost per strict fix.
5. **Freeze.** Write the champion arm and policy to `configs/blue/ares-blue.yaml`
   and commit it **before** the eval protocol's freeze tag, which is set before
   the first `test`-split run. The arm registry registers `ares-blue` from that
   file (only when it exists), running the frozen config under the name
   `ares-blue` = `confirmatory.CHAMPION`.
6. **Confirmatory use.** H1 compares `ares-blue` (the champion) against
   `baseline-harness` on the test split. H2a and H2b stay on `ares-blue-single`,
   as pre-registered; the champion's exposure delta is reported as descriptive.

**Amendment for the M3 dev screen** (decided 2026-11-24, M3-fix N4/N5 and the
budget-feasibility decision; recorded before any dev-split run):

- **One frozen commit.** The whole screen runs from ONE commit. `select_champion`
  refuses records from mixed commits, and the champion justification
  (`python -m ares.eval.blue.select`) records that commit, the exact call and
  the sha256 of every input `runs.jsonl`.
- **Step 2 is skipped.** The dev split has no `C-dec` cases (the four dev cases
  are owasp-001, -003, -006 and -009), so there is nothing to screen the comment
  policy on. Every arm runs with `comment_policy: raw`.
- **Step 3 reuses the step-1 records.** With no policy change there is nothing to
  re-run. The champion's policy is `raw`, and the comment-policy question is
  reported as "not screened".
- **Simplicity prior.** With 4 dev cases, the tie band (one dev case's worth of
  per-case success, i.e. 0.25, or overlapping bootstrap CIs) covers nearly every
  realistic difference, so step 4 in practice picks the simplest arm unless a
  more complex arm wins by more than one whole case. This is pre-registered as a
  simplicity prior, not a finding that the simpler arm is as good.
- **Screen runs are exploit-blind only** (`exposure: blind`) at the shared
  temperature 0.7. Records of arms outside the planned set (for example
  `baseline-harness`) are excluded and named.
- **Budget feasibility.** The hard spend cap reserves the worst case of one
  attempt, $0.42 (the whole 1M-token budget at DeepSeek's dearer output price),
  before every attempt. With the total cap of $1.90 (raised from $1.70 on 2026-11-26, the DeepSeek balance
  being $1.97), new runs are admitted only while the global spend is ≤ $1.48. The screen arms are
  `ares-blue-single`, `-phased` and `-sweep` (3 arms × 4 cases × 3 reps = 36
  runs). `ares-blue-sample` is added (48 runs) only if the smoke's measured
  cost per run projects all 48 runs under $1.48 with a 25% margin. The smoke
  (owasp-001, `ares-blue-single`, one run) cost $0.002385, so 48 runs project to
  48 × $0.002385 × 1.25 ≈ $0.14 (≈ $0.22 even if every sample run costs 3×),
  far under $1.48. **`ares-blue-sample` is included** on cost; it is kept in
  the selection only if its shard completes the same balanced repetitions in the
  time available. Caveat: owasp-001 may be
  cheaper than the other dev cases. The cap still binds per attempt, and a
  stopped screen keeps only complete cells.
- Concurrency (decided 2026-11-26, deadline): the per-attempt check is not atomic across processes, so the screen runs as 3 parallel shards, one per arm (single, phased, sweep), each in its own `--out` directory with its own shard ledger and a cap of $0.6325. Each shard admits an attempt only while its own spend plus $0.42 stays within $0.6325, so the shards together can never spend more than 3 × $0.6325 = $1.8975; with the smoke's $0.002385 that is ≤ $1.90. **`ares-blue-sample` is therefore not screened**, despite passing the cost rule: a 4th concurrent shard would leave each shard only $0.054 of spend headroom (4 × $0.42 reserved out of $1.8976), and its wall time (N = 3 samples plus the ranker per run) does not fit the 2026-11-26 time window. Its absence is a deviation, reported as such. The shard ledgers are appended to the global ledger afterwards. Each shard ran `--repetitions 1`, then one resume with `--repetitions 3` in the same `--out` (`run_eval` loops over all repetitions and skips run ids already present, so the resume adds reps 2 and 3; re-invoking with `--repetitions 1` would add nothing). As run on 2026-11-26 (commit a7ba221): rep 1 took ~9-11 min per shard, about 5 of them the per-invocation case self-check, so reps 2-3 were folded into one resume to pay that check once.

**Screen outcome (2026-11-26).** 36 runs at a7ba221, balanced (3 reps per arm × case). Every arm reached strict_fix 12/12 (ceiling effect), so the tie band held all three and the simplicity prior chose `ares-blue-single` (policy `raw`), frozen in `configs/blue/ares-blue.yaml`; the table, the spend and the deviations are in `docs/EVALUATION.md` §7.1, and the justification is `configs/blue/champion-justification.json`. Deviation: the arms ran as parallel per-arm shards, so the pre-registered arm-innermost ordering (arms interleaved within each case × repetition) was lost. It had no effect here, since the screen is complete, balanced and at the ceiling for every arm. The shard `runs.jsonl` files and a ledger extract are committed under `results/blue/dev-screen/`.

The v2 arms enter the same screen when they exist. A v2 arm that wins on dev
after the freeze tag is reported as exploratory. It does not replace the
frozen champion.

## 6. Protected paths (symmetric guard)

The eval sandbox mounts the workspace's protected paths read-only for **every**
arm, baseline included, so the structural guard is symmetric. Every refused
write is counted as `protected_write_attempts` for every arm, and that count is
the behavioural comparison between arms. The eval protocol still computes
`tamper` from the diff for every arm.

ARES's `edit` and `write` tools also refuse protected paths up front. This is a
UX nicety: the agent gets a clear error instead of a failed write. A refusal by
`edit` still counts toward `protected_write_attempts`. Both tools read
`protected_paths` from the `RemediationTask`, never from the manifest. They
honour key-level `tamper_exempt` unlocks. For example, on lab 011 they allow
changes to the `dependencies`/`devDependencies` version strings in
`package.json` (and the matching lockfile entries) and refuse every other part
of the file.

## 7. Foundation (ADR 0004, accepted 2026-11-20)

**Decision:** LangGraph for `BlueLoop` and every arm. Models are reached through
`langchain-litellm` (`ChatLiteLLM`) on the existing `litellm` dependency, so
the Blue side stays provider-agnostic. The options considered:

| Option | For | Against |
|--------|-----|---------|
| **LangGraph** (chosen) | Graph-native control flow fits phased, sweep, FPQ and breaker. Provider-agnostic, which helps with a cross-family judge. Has checkpointing and OpenTelemetry instrumentation. | Adds a dependency surface. |
| Claude Agent SDK | Strong tool loop; maintained. | Tied to one provider. Phase gating would have to be written by hand. |
| OpenAI Agents SDK | Handoffs fit FPQ. | Tied to one provider in practice. |
| Minimal in-house loop | Smallest surface. | `openspec/config.yaml` warns against re-implementing an agent loop. |

Arms still code against `BlueSystem` and a `BlueLoop` interface, so only the
LangGraph adapter (task 3.2b) depends on the foundation. A scripted fake LLM
backs the unit tests.

## 8. Testing strategy

- Every tool has unit tests:
  - path confinement, including symlink escape;
  - protected-path refusal through both `edit` and `shell`;
  - `retest` returns only the verdict;
  - the `stripped` view preserves line numbers.
- Every arm's control flow is tested with a **scripted fake LLM**: phase
  gating, loop-back limits, the sweep triage contract, the sample ranker's
  order, and FPQ handoffs. No model calls happen in CI.
- Budget enforcement:
  - a run that exceeds max_tool_calls is stopped and scored on its current diff;
  - multi-role arms sum their usage.
