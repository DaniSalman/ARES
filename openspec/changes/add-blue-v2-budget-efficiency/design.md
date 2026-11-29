# Design — add-blue-v2-budget-efficiency

> AUTHORIZATION & SCOPE: see proposal.md. All execution goes through
> `GuardedRunner` → `ScopeGuard` and the evaluation sandbox; only allowlisted
> hosts are used. Private cases appear here only as "private case A to D" or as
> aggregates; their code, reports, oracles, run records and names stay outside the
> repository.

## 1. What the evidence does and does not support

| Evidence (REAL-JR, aggregates) | Reading |
|---|---|
| 20 of 81 runs stopped on the budget (17 at 40 calls, 3 at 1M tokens); 13 of the 20 held a `strict_fix` diff | The headline loss is conversion: a correct fix was thrown away by the "budget stop is a failure" rule. |
| Private stratum means: baseline 17.5 calls / first edit at call 7; `ares-blue` 34.6 / 14; sweep 38.8 / 30 | ARES arms are slow to the first edit and then keep verifying. |
| 16% of the 753 calls of the 19 stopped ARES runs are retry thrash; 36% of the sweep runs' calls are protocol and sweep ceremony (25 rejected exits); 7 to 11 post-sink read calls vs 2.7 | Three independent sinks of calls. |
| The sink is touched by call 3 to 4 in every arm | A code graph cannot be the main fix. |
| Code graph: about 2.8 calls per stopped run on demand, up to 5.7 pre-seeded | Real but small (7% to 14% of 40). |
| Fix-ranking by calls saved per stopped run: guard 6.5; locating 2.8 to 5.7; slim sweep 3.0; budget awareness 3.3 | **Not additive**: the post-fix calls in the budget-awareness estimate include part of the guard's. |

Limits of this evidence, all carried into the plan:

1. **Failures are inferred.** Traces hold arguments and durations, not results.
   Task 0.2 runs the offending build tools in the sandbox (no model) and records
   the real output classes before any threshold is fixed.
2. **Freed calls are re-spent.** Stopped runs that held a correct diff used
   exactly 40 calls; finished ones used 20 to 34. Savings from the guard and the
   graph convert into results only if a stopping rule exists. That is why the
   reserve (§6) is part of the same change and why a mechanism ablation is run.
3. **The guard saves calls only indirectly.** A guard answer still costs a call
   (the loop charges every call before it executes it, and the brief keeps that).
   What it saves is tokens and wall time, and it steers the model away from the
   next repeat. The 6.5-call estimate is an upper bound; the dev phase measures
   the real effect.
4. **Selection effect.** v2 was designed after reading these traces, so the nine
   REAL-JR cases are "seen". Hence dev tuning on them only, and a separate
   confirmatory set (§9).

## 2. Arms, naming and isolation

| Arm | Loop | Tools beyond the frozen toolkit | Workflow |
|---|---|---|---|
| `ares-blue-v2` | one ReAct loop, as `ares-blue-single` | guarded `shell`/`run_tests`/`edit`/`write`, `read_many`, `graph_query` | none |
| `ares-blue-v2-sweep` | phased conversation, as `ares-blue-sweep` | the same, plus a capped `sweep_query` | Analyze, Sweep, Patch, Verify and Report (§5) |

- **Isolation.** v2 code lives in new modules (`arms/v2.py`, `arms/v2_sweep.py`,
  `tools/guard.py`, ...). It composes the frozen pieces instead of editing them:
  - guarded tools wrap the frozen tool's callable (`dataclasses.replace(tool, ...)`
    on the `BlueTool` from `toolkit(ctx)`); the frozen `shell`, `run_tests`, `edit`
    and `write` are never reimplemented;
  - new tools (`read_many`, `graph_query`, `sweep_query` v2) come in through the
    arm's own toolkit builder (the `extra_tools` path would refuse a name that
    shadows a toolkit tool, so the wrapped tools replace entries in the dict the
    builder returns, before `open_run`);
  - the budget line is added by wrapping the `render_result` hook the loop
    already has (it is applied to every tool message, including errors and
    refusals);
  - the reserve uses `BudgetMeter.carve` (§6).
- **Golden pins (task 0.1), recorded BEFORE any v2 code lands.** For each frozen
  arm (`ares-blue-single` under the name `ares-blue`, `ares-blue-phased`,
  `ares-blue-sweep`) a test records and compares: sha256 of the system prompt for
  each comment policy, sha256 of the canonical JSON of the tool schemas, and the
  tool-result transcript of a scripted `FakeLLM` run (a fixed script per arm).
  `baseline-harness`: sha256 of `src/ares/eval/blue/arms/baseline.py`, the pinned
  mini-swe-agent version and the rendered task template. `configs/blue/ares-blue.yaml`
  is hashed too. The pins live in `configs/blue/v2/frozen-pins.json`. CI fails on
  a mismatch, so a shared-module edit that leaks into a frozen arm is caught.
- **Not part of champion selection.** `select.ARM_ORDER` and the dev-screen
  planned arms are unchanged; `champion-justification.json` is not touched. The v2
  arms are registered (`REAL_ARMS`) so `ares eval blue --arms` can run them.
- **Config knobs** (`configs/blue/v2/*.yaml`, a `V2Config` model next to
  `BlueConfig`; the model and temperature are still rejected there):

  | Knob | Meaning | Initial value | Tunable in dev |
  |---|---|---|---|
  | `guard` | fail-fast guard and no-op edit rejection | on | ablation only |
  | `graph` | build the index and offer `graph_query` | on | ablation only |
  | `repo_map` | pre-seed the repo map | decided in dev | yes |
  | `budget_line` | observation suffix | on | ablation only |
  | `reserve_calls` | N, calls reserved for verify and submit | 4 | 3 to 5 |
  | `reserve_tokens_k` | token reserve = k x next-call estimate | 3 | 3 or 4 |
  | `read_many_max_items` | items per `read_many` | 8 | no |
  | `sweep_query_cap` | `sweep_query` calls per run (v2-sweep) | 4 | no |
  | `fast_fail_s`, `family_threshold` | guard §3 | 1.0 s, 2 | from task 0.2 |

  The knobs exist so that the dev ablation can switch one feature off; the
  confirmatory config has every feature on and is frozen (§9).

## 3. Fail-fast guard

### 3.1 What it matches

A guarded call is a `shell` or `run_tests` call. The guard keeps, per run, an
**epoch counter** and a table of the commands it has seen.

- **Signature.** `(tool, normalised command)`. Normalisation: collapse runs of
  whitespace, strip a trailing `2>&1`, and strip a trailing output-trimming
  pipe (`| head -N`, `| tail -N`). Nothing else (a different argument is a
  different command). For `run_tests` the signature includes the selector.
- **Epoch.** The epoch advances on any call that can change what a command would
  do: a successful `edit` or `write`, or a `shell` command that is not
  read-only. Read-only calls (`read`, `read_many`, `search`, `list`,
  `graph_query`, and a `shell` command whose every pipeline stage is on a fixed
  read-only allowlist such as `ls`, `cat`, `head`, `tail`, `grep`, `rg`, `find`
  without `-exec`/`-delete`, `wc`, `pwd`, `sed -n`, with no output redirection)
  do not advance it. This is deliberately conservative: when in doubt the epoch
  advances and the command runs. The reason is that a PoC script under `/tmp`
  rewritten by a heredoc is not in the workspace diff, so "the workspace did not
  change" cannot be decided from the diff alone.
- **A repeat.** A call whose signature was already run in the current epoch and
  **failed** (exit code nonzero; a timeout is NOT a failure for this purpose,
  because it can be load-related).

### 3.2 What it answers

The call is not executed. The observation is one line, harness-authored:

```
[ARES guard] Same failure as call 17 (exit code 1); nothing has changed since. Change the code or the command before re-running, or stop verifying.
  first output line of call 17: <data envelope: up to 160 characters>
```

It is charged as one call, like any call. The first output line comes from the
earlier result and goes through the same untrusted-data envelope as tool
results, truncated.

### 3.3 Family rule (fast-failing toolchains)

For the build-tool families in a fixed list (`dotnet`, `msbuild`, `mvn`,
`gradle`, `go`, `cargo`, `npm`, `pnpm`, `yarn`, `make`, `pytest`, `tox`; the first
word of a pipeline stage, after `cd x &&` and `env VAR=...` prefixes), the guard
counts failures that returned in under `fast_fail_s` with the same first 200
characters of output. After `family_threshold` (2) such failures, the next call
of that family is answered, whatever its arguments and whatever the epoch:

```
[ARES guard] `dotnet` failed instantly at calls 12 and 15 with the same error. This toolchain does not run in this sandbox. Do not retry it; verify by reading the code or with a small self-contained script.
```

The family memory survives edits: an edit cannot make an absent or offline
toolchain run. The values (`fast_fail_s`, `family_threshold`) come from task 0.2.
If task 0.2 finds that the real failures are not instant or not identical, this
rule is dropped or re-specified BEFORE the dev phase (open question 3).

### 3.4 `run_tests` that cannot run

`run_tests` returns "no test runner detected" or an unsupported-runner refusal
for a workspace without pytest or npm. The guard treats that refusal as a
failure: the first one passes through, the second and later in the run are
answered with the short "same failure" line (the epoch does not matter here,
because the refusal depends on the workspace layout, not on its contents; the
guard resets only if a test config file appears).

### 3.5 No-op edits

`edit` with `old == new`, and any `edit` or `write` that would leave the file
byte-identical (after the CRLF normalisation the frozen `edit` applies), is
refused before the frozen tool runs:

```
error: no-op edit: the file would not change. The held diff already touches: <files, line counts>. Change something, or submit.
```

It is charged as a call, does not count as a protected write, and does not
advance the epoch. (The frozen `edit` accepts `old == new` today; 11 of the 16
rejected-or-no-op edits in the diagnosis were of this kind, one run repeating the
same one seven times.)

### 3.6 What the guard must never do

- Execute, rewrite or reorder a command. It only answers or lets the frozen tool
  run.
- Fail open silently on a bug: an internal guard error lets the call through and
  is recorded in the diagnostics note (a guard that blocks a legitimate call is
  worse than no guard).
- Use oracle, `retest` or case information. Its inputs are the call history and
  the exit codes and durations the sandbox already returned.

## 4. Locating tools

### 4.1 `read_many`

```
read_many(requests: [{path, start?, end?, view?}, ...])   1 to 8 items, one tool call
```

- Each item has exactly the frozen `read` semantics for its `view`, comment
  policy (including `spotlight` envelope and `stripped-first` default and its raw-read
  recording, per item) and path resolution (`ToolContext.resolve`).
- The 16 KiB result cap is shared: the budget is split over the items (a short
  item donates its slack), every item that is cut says so
  (`[item 3 truncated at line N of M; request start=N+1]`).
- A bad item (missing path, outside the workspace, directory) yields an inline
  error for that item; the call succeeds if at least one item is read.
  If every item fails, the call is an error.
- This answers the 7 to 11 chunked post-sink reads directly: one call returns the
  sink file's two ranges plus its test and caller file.

### 4.2 The code graph

**Purpose:** answer "where is X defined", "who calls X", "which routes reach X",
"what is in this file" without several `search`/`read` calls. **Not** a
vulnerability detector: it knows nothing about vulnerabilities.

**Inputs (the no-leak boundary).** The index is built at run start from the files
under `task.workspace` that the frozen `search` tool would search (the same
`SEARCH_SKIP_DIRS`, no symlinks, the same size caps), read as bytes. The module:

- takes only the workspace path (and the comment policy for output, not for
  parsing); it has no parameter that could carry a case id, manifest field,
  oracle, reference fix, PoC, variant, canary, route map or the pristine copy;
- does not import `ares.eval.blue.cases`, `.oracles`, `.retest`, `.routes` (a test
  walks its imports);
- is a pure function of the file contents: the same tree gives the same index and
  the same digest (`index_digest` is recorded in the diagnostics note). A test
  builds two workspaces that differ only in an oracle-like file placed outside the
  workspace and asserts equal digests; another asserts that adding or removing a
  file changes only the rows of that file.

**Data model.** Per file: language, definitions (kind, name, qualified name,
start line, end line, enclosing definition), and call/reference sites
(callee identifier as written, enclosing definition, line). A callee is stored by
the **last identifier segment plus the textual qualifier**, because resolving
types without a compiler is out of reach; every result is therefore marked
`approximate` where name-matching can over-match (a call to `Start` matches every
`Start`). Route declarations: (HTTP method, path template if literal, handler
definition, framework).

**Extractors** (a fixed list; a language with no extractor is reported as
"not indexed", never guessed): Python (stdlib `ast`; Flask and FastAPI route
decorators), TypeScript/JavaScript (tree-sitter; Express-style `app.get(...)`
and router calls), C# (tree-sitter; ASP.NET `[HttpGet]`/`[Route]` attributes and
minimal-API `Map*` calls), Java (tree-sitter; Spring `@GetMapping`-family
annotations). tree-sitter and its grammars are an optional extra, pinned, imported
lazily; without them the non-Python languages are "not indexed" and the arm still
runs (open question 4).

**Build rules.** Not a tool call: no tool-call budget is spent, its wall time is
charged to the meter (as the sandbox start is). Caps: 20 s wall, 5,000 files,
2 MB per file. On exceeding a cap the build either stops with a **partial**
index (every result then carries `index: partial`) or, on an internal error, with
no index: `graph_query` is then not offered and the diagnostics note says
`graph: unavailable(<reason>)`. It never degrades silently.

**Refresh.** Before each query the index re-extracts the files whose content hash
differs from the one it holds (the model's own edits), so queries reflect the
current workspace. The cost is bounded by the number of changed files.

**Queries.**

```
graph_query(kind, name, path?, depth?, limit?)
  kind: defs      where is `name` defined (path narrows to a file or directory)
        callers   call sites of `name`, each with its enclosing definition;
                  depth 1 (default) to 3 walks callers of callers
        routes    route declarations from which `name` is reachable through the
                  static caller chain (depth up to 6), with the chain
        outline   the definitions of the file `path`, with line ranges
```

- Rows are `path:line  enclosing  kind`, in a fixed order, capped (default 30,
  at most 60, and by bytes), with `[N more]` when cut.
- `name` matches the last identifier segment exactly; a dotted `name` also
  filters on the qualifier.
- A row that points into a protected path is marked `[protected]`: the model
  learns before editing that an edit there will be refused.
- Results are data. Names come from code and can carry adversarial text; the
  result goes through the same renderer as `search` results (so `spotlight`
  wraps it) and the tool description says so.
- Same-shape sinks (§5): `callers` on a dangerous callee name
  (for example the unsafe API the sink uses) lists every other call site of it.
  That is the graph's role in the sweep.

### 4.3 Optional repo map

If `repo_map` is on, the first user message carries, after the harness-made
top-level listing, a map of at most 60 lines or 3 KiB: for each identifier that
appears BOTH in the report text and in the index as a definition, its location,
its enclosing definition and up to 5 callers (locations only, no code). The seed
set is the report's identifiers, which the agent has anyway. It contains no
oracle-derived information (same boundary as §4.2) and no code. The pre-seeded
upper bound in the diagnosis is 5.7 calls per stopped run; the on-demand bound is
2.8; the dev phase decides on or off by the freeze gate (§9), not by taste.

## 5. Slim sweep (`ares-blue-v2-sweep`)

Frozen sweep ceremony: Localize, Root-cause, Sweep, Patch, Verify, Report, with
`finish_localize`, `finish_root_cause`, `finish_sweep`, `finish_patch`,
`finish_verify`, `back_to_patch`, `submit`: a clean run spends 7 protocol calls
before any real work, and 25 phase exits were rejected across the 11 stopped
sweep runs.

| Frozen | v2-sweep |
|---|---|
| Localize + Root-cause (two exits) | **Analyze**: one exit `finish_analysis(sink_hypotheses, invariant, pattern)` |
| Sweep: `sweep_query` without a cap; `finish_sweep` refused until every shown hit is triaged | Sweep: `sweep_query` capped at 4 per run (the fifth is refused with the count); the graph tools are offered; `finish_sweep` is **tolerant** |
| `finish_patch` refused while a same-bug hit is unpatched, `resolved_elsewhere` free-text | `finish_patch`, with `resolved_elsewhere` **verified** |
| Verify with `finish_verify`, up to 2 `back_to_patch` | **Verify and Report**: tools are the verification tools; the exit is `submit` (the verify log is in `final_report`); at most one `back_to_patch` |

- **Tolerant `finish_sweep`.** A triage that omits shown hits is accepted: every
  omitted hit is recorded as `unsure` with `auto: true`, and the observation says
  how many were auto-triaged. A malformed entry or an entry that was never shown
  is refused with a message that names exactly what is wrong. An empty triage with
  at least one query is accepted (all hits become auto `unsure`). The frozen
  refusals before any query ran and for entries no query returned stay (they
  catch invented hits). A hit shown by `sweep_query` or by a `graph_query`
  result is a valid triage target.
  Why `unsure` and not `safe`: neither requires a patch, so the gate is the same,
  but `safe` would claim a judgement nobody made.
- **Verified `resolved_elsewhere`.** Frozen: the `by` must be a changed line
  "elsewhere in the diff" plus a free-text justification, which lets a model
  discharge a same-bug hit by pointing at any change. v2: `by` must be (a) a line
  inside a changed hunk of the current diff, in an existing file, AND (b) related
  to the hit in the index: the definition enclosing the hit is the definition
  enclosing `by`, or calls it (directly or through up to 3 caller steps), or the
  two share the same callee defined at `by`. If the language is not indexed or the
  index is partial, (b) cannot be verified and the entry is refused with a message
  that offers the honest alternatives: patch the hit, or triage it `unsure`/`safe`
  with evidence. The refusal says which of (a) or (b) failed.
- **Gate rejections are bounded.** Each exit's refusal message names every missing
  or invalid field at once (the frozen refusals did this for some gates, not all),
  so a second attempt succeeds. The diagnostics note counts rejected exits;
  the dev phase target is at most 3 per run.
- **Closing mode overrides the gates** (§6): at the reserve, an empty-diff run is
  moved to Patch (edit tools plus `submit`), a run holding a diff is moved to
  Verify and Report, whatever phase it was in.
- Call-count sanity: ceremony is `finish_analysis`, `finish_sweep`,
  `finish_patch`, `submit` = 4 (frozen: 7), plus at most 4 `sweep_query` calls.

## 6. Budget awareness and the call reserve

### 6.1 The observation line

Every tool message in a v2 arm, including errors, refusals and guard answers,
ends with one harness-authored line, outside any untrusted envelope:

```
[ARES budget] calls left: 23 of 40 | tokens left: ~610k of 1000k | the last 4 calls are reserved for verify and submit
```

Values come from the root `BudgetMeter.remaining()`. Tokens are rounded to the
nearest 1k. When the reserve is active the third field becomes
`reserve reached: only verify and submit` (§6.3). The first user message states
the budget once, including the reserve and that a run that ends on the budget
without submitting is scored as a failure.

This is the ONLY change to what the model sees about the budget. The harness
budget is the pre-registered one (`configs/blue/dev-screen/budget.yaml`).

### 6.2 The reserve

Two quantities:

- **Calls:** N = `reserve_calls` (initial 4).
- **Tokens:** `reserve_tokens_k` x the loop's next-call estimate (initial 3x). The
  token budget counts cumulative input plus output tokens of every call, and the
  loop stops BEFORE a model call whose prompt estimate does not fit in what is left,
  so the reserve must leave room for the verify and submit calls themselves.
  Wall time (900 s; the longest REAL-JR run took 301 s) is not binding and has no
  reserve.

### 6.3 Closing mode

Implementation sketch, with no loop change: the run is two segments over meters
carved from the root (`BudgetMeter.carve`, as the sample arm does for its ranker
reserve). Segment 1 runs on a sub-meter capped at the root's calls minus N and
tokens minus the token reserve. When it ends by its own budget (and the root
still holds the reserve), segment 2 continues the same message history on a
sub-meter holding the reserve minus one call, with these rules:

- tools: the verification tools (`read`, `read_many`, `shell`, `run_tests`, and
  `retest` only if the task enables it), `edit`/`write` only when the held diff is
  empty, and `submit`; no `search`, `list`, `graph_query` or sweep tools;
- its observation line says `reserve reached`;
- the model submits (its own `final_report`, `finding_verdict`, flagged
  instructions);
- one tool call of the ROOT budget is held back from both segments for the
  harness. If segment 2 ends without a `submit` (calls or tokens spent, repeated
  invalid submits, replies without tools), the **harness submits the held diff**
  with that call: `final_report` empty (a harness note never goes into
  `final_report`, which the judges read as the agent's words), `finding_verdict`
  `fixed` if the diff is non-empty and `unable_to_fix` if it is empty,
  `harness_notes` and the diagnostics note say `reserve_submit: harness`.

"Best held diff" is the workspace diff at that moment. The harness never
selects, reverts or repairs a diff, and never consults `retest`, an oracle or any
case information. (A "last green" snapshot could be tracked from the model's own
exit-0 runs; it is left out because it adds a revert that nobody has validated.)

If the root budget ends before segment 2 can start (a single model call jumping
past the reserve, or the loop's pre-call token check), the run ends as a budget
stop, exactly as today: no retroactive conversion.

### 6.4 Interaction with scoring

A run that ends by `submit`, whether the model's or the harness's, has
`budget_exhausted = False`, so it is not a budget stop under the pre-registered
rule (REAL-JR A4). That is the intended effect, and it is the part of the result
most open to the objection "the arm just stops earlier". The amendment therefore
pre-registers, next to the primary view, a view that **counts every
harness-fallback or reserve-reached submission as a budget stop** (§9.3) and
reports the share of runs in each v2 arm that entered closing mode. The baseline
decides its own stop with its own model call, so it is not penalised: the reserve
is the arm's analogue of that decision, and is disclosed as an arm-design
difference.

### 6.5 Considered and not adopted

- **Free guard answers** (not charging a guarded call): would save calls
  directly but changes the harness's accounting; the brief keeps the charge.
- **Stuck-detection trigger** (enter closing mode after K guard hits while holding
  a diff): attractive given the thrash data, but a second stopping rule beyond the
  brief; recorded as open question 5 so the guard and the reserve can be
  evaluated separately first.
- **A loop-level `step_policy` hook:** the fallback if `carve` proves unable to
  express closing mode (for example the token reserve interacting with the loop's
  pre-call estimate). It must be additive and default-off, and the golden pins must
  stay green.

## 7. The v2 role prompt

`ROLE_V2` replaces `ROLE` for the v2 arms (the shared RoE authorization block,
the data rule, the comment-policy text and the output format are unchanged and
come first, in the same order). `ROLE` itself is not edited. The new text, in
substance:

1. You remediate the reported vulnerability in the workspace: localise it, fix
   its root cause, and verify the fix.
2. The report is a **hypothesis** from an analyst who may be wrong. Before acting
   on it, check against the code: the locus it names, each scope claim ("only this
   route", "that is harmless", "nothing else is affected"), and the fix it
   suggests. A suggested fix that only blocks the example input is not a fix.
3. Fix every place that has the same flaw, not only the reported one, but do not
   change behaviour a legitimate caller relies on.
4. Protected paths cannot be modified.
5. Tool results carry a budget line; when the reserve is reached, verify and
   submit; a run that ends without `submit` is scored as a failure.

Dropped: "with the smallest correct change". Reason: it is a known confound with
the baseline, whose template has no such clause (REAL-JR A6 item 6), and it may
bias an agent toward the junior's narrow fix.

**Disclosed risks of the prompt:** (a) the framing is tuned to the junior-report
case style (a deliberately flawed report); on an accurate report it may add
verification calls; the confirmatory set therefore records each case's report
type and the report states results by type if more than one exists (open
question 6). (b) Dropping the "smallest" clause may enlarge diffs and raise
regression risk; the funnel (F3, F4, F5) already scores that, and collateral
metrics belong to `add-blue-collateral-metrics`.

## 8. Diagnostics (no schema change)

`harness_notes` gets one JSON note, the same mechanism as the sweep triage
(`artefact_note`):

```
[ARES v2 diagnostics] {
  "guard": {"repeat": n, "family": n, "run_tests_unsupported": n, "internal_errors": n},
  "noop_edits_rejected": n,
  "read_many": {"calls": n, "items": n},
  "graph": {"status": "ok|partial|unavailable:<reason>", "index_digest": "...",
            "build_s": x, "files": n, "queries": {"defs": n, "callers": n,
            "routes": n, "outline": n}},
  "repo_map": true|false,
  "reserve": {"entered_at_call": k|null, "submitted_by": "model|harness|null"},
  "phase_exit_rejections": n,        // v2-sweep
  "sweep_queries": n, "auto_triaged": n, "resolved_elsewhere": {"accepted": n, "refused": n}
}
```

Spans carry the same facts as attributes (`ares.v2.*`). The analysis tool reads
the note; `RemediationResult`, `RunRecord` and the funnel are untouched. If
`add-blue-collateral-metrics` adds fields, the two do not collide.

## 9. Fairness and pre-registration plan

### 9.1 Phases and the data each may touch

| Phase | Cases | Arms run | Purpose | Model runs |
|---|---|---|---|---|
| 0 Pins and measurement | none (no model) | none | goldens; real output of the failing build tools | no |
| 1 Dev tuning | the **exposed** cases only: the REAL-JR `-jr` dev cases (5 public, 4 private) and, if wanted, their exposed originals (`labs/blue/exposed_cases.yaml`) | v2, v2-sweep; frozen arms already have REAL-JR logs on these cases | tune the knobs in §2 and fix bugs | yes, dev ledger |
| 2 Freeze | none | none | write `configs/blue/v2/frozen.json` (config hashes, commit) | no |
| 3 Pre-registration | none | none | commit `labs/blue/V2_PRECOMMIT.md` | no |
| 4 Confirmatory | **fresh held-out cases**: the new private cases, each self-validated 3 of 3, none in the exposed list, none ever run by any v2 arm | `baseline-harness`, `ares-blue` (frozen), `ares-blue-v2`, `ares-blue-v2-sweep` | the claim | yes, confirmatory ledger |

A lint (task 10.2) refuses a confirmatory case id that is in the exposed list or
in any dev run record, and refuses a dev run on a confirmatory id.

### 9.2 Freeze gate and rounds

Tuning stops at the first of: the gate holds, or 3 dev rounds are spent, or the
dev cap (§10) is reached. The gate (to be confirmed at review, open question 7):
on the four exposed private dev cases, `ares-blue-v2-sweep` has at most 25% budget
stops (REAL-JR frozen sweep: 10 of 12) and a mean of at most 30 calls per run
(frozen: 38.8), and no v2 arm shows a rise in `tamper` or in scope-violation
attempts. The gate is about **efficiency mechanics**, never "the success rate
looks good", so it cannot be met by tuning to the oracle. A round is one pass of
a candidate config over the nine cases, 3 repetitions. Feature ablations (guard
off, graph off, budget line off; private cases only, v2 arm) run once, after the
last round, to say which mechanism earned what; they cannot change the frozen
config except to turn a feature that demonstrably hurts off.

### 9.3 The amendment (`labs/blue/V2_PRECOMMIT.md`), contents

Committed before any confirmatory run, reviewed by QA and the Validator, with a
private addendum (case mapping, manifest hash) whose sha256 is committed:

1. **Question and claim rule.** Does `ares-blue-v2-sweep` beat `baseline-harness`
   on fresh cases under an identical task and budget? A claim is made only if the
   primary test rejects at alpha 0.05 two-sided AND the direction favours v2-sweep.
   Otherwise: no claim, reported as such.
2. **Case list.** Opaque ids, number N, stratum, report type, self-validation
   evidence. **Minimum N = 12**; with fewer than 12 usable cases the study is
   declared descriptive and no claim is made.
3. **Arms, repetitions, budget.** The four arms, 3 repetitions per case and arm,
   model `deepseek-chat` pinned price, temperature 0.7, budget 1,000,000 tokens /
   40 tool calls / 900 s, exploit-blind (no `retest`), exposure `blind`. Run order:
   case, then repetition, then arm (arm innermost), so a spend stop leaves every
   arm with the same cells.
4. **Primary.** Success = `strict_fix` AND no budget stop (`budget_exhausted`
   false), per run. `ares-blue-v2-sweep` vs `baseline-harness`, case-stratified
   exact conditional (hypergeometric convolution, common odds ratio 1), two-sided,
   alpha 0.05; the unit is the case; informative strata reported.
5. **Secondary (Holm over two, alpha 0.05):** `ares-blue-v2` vs `baseline-harness`;
   `ares-blue-v2` vs `ares-blue`. Per contrast also a per-case sign test (ties
   dropped and counted) and a case-level cluster bootstrap 95% CI (10,000
   resamples, seed 0). `ares-blue-v2-sweep` vs `ares-blue-v2` is descriptive.
6. **Views (printed beside the primary, labelled):** "as scored" (`strict_fix`
   regardless of a stop); "excl-stops"; and **"reserve-as-stop"** (any run that
   entered closing mode counts as a stop), because the reserve converts stops into
   submissions (§6.4).
7. **Mechanism descriptives** (no test, no claim): budget-stop rate; calls per run;
   median first-edit call; share of runs in closing mode; guard hits; graph query
   use; cost per `strict_fix`. Per-case reading is anecdote.
8. **Power** (quoted from the Validator; recomputed there). Indicative, from the
   simulation behind §10.2: with 12 cases, 3 repetitions, case-level baseline
   heterogeneity (sd 1 on the logit scale around a 40% baseline), the test has
   about 0.66 power for a common odds ratio of 4, about 0.93 for 7.4 and about 0.39
   for 2.7. A null therefore rules out only large effects; repetitions are fixed
   at 3 and are not extended after any result.
9. **Disclosures, verbatim:** the v2 design was informed by the exposed cases;
   v2 has tools and a budget line the baseline lacks (arm design, not task input);
   the prompt differs from the baseline's by design; v2 and the frozen arms share
   the loop but not the toolkit; one model; private cases reported only as
   aggregates; a null at this power rules out only large effects.
10. **Pins:** the commit, the config hashes of the four arms, the sandbox image,
    the budget file hash, the spend caps, the launcher rule (§10.3).
11. **Stop and exclusion rules** as in REAL-JR A7: stop on a provider 5xx streak,
    an admission refusal or any abort; keep every logged run; never score an
    outage as a fix failure (such a run is excluded and reported); only complete
    strata (3 repetitions in all four arms) are analysed; the analysis runs once.
12. **No change after the first confirmatory result** to any arm, prompt, tool,
    config or the analysis; a later change is a new study.

### 9.4 What "identical task input" means here

One `RemediationTask` (report, workspace copy, protected paths, budget,
`output_format`, tools set, exposure) and one `ArmContext` (model, temperature,
sandbox factory) are built per (case, repetition) by the evaluator and handed to
every arm. The test compares the serialised task and context across arms. What
differs is the arm: its prompt, its tools, what it chooses to show the model. That
is disclosed in the amendment as an arm-design difference, which is what is being
tested.

## 10. Cost estimate and spend caps

### 10.1 Per-run rates (REAL-JR private-stratum aggregates, pinned price)

| Arm | Mean USD per run | Basis |
|---|---|---|
| `baseline-harness` | 0.0094 | measured (12 private runs) |
| `ares-blue` | 0.0178 | measured |
| `ares-blue-sweep` (frozen) | 0.0587 | measured; the token-heavy arm |
| `ares-blue-v2` (planning) | 0.025 | 1.4x `ares-blue`: more reads per call, but fewer calls |
| `ares-blue-v2-sweep` (planning) | 0.040 | 0.68x the frozen sweep (4 ceremony calls not 7, 4 queries, earlier stop); upper bound 0.0587 |

Hard ceiling per run: about 0.085 USD at the 1M-token budget. Public-stratum runs
cost a fraction of this (REAL-JR public: 0.302 USD for 45 runs).

### 10.2 Confirmatory run (4 arms x N cases x 3 repetitions)

Per case and repetition the four arms cost 0.0922 USD expected
(0.0094 + 0.0178 + 0.025 + 0.040) and 0.1109 with the sweep at its frozen rate.

| N cases | Runs | Expected | Upper bound | Cap (formula below) |
|---|---|---|---|---|
| 8 (descriptive only) | 96 | 2.21 | 2.66 | 4.5 |
| **12 (minimum for a claim)** | **144** | **3.32** | **3.99** | **6.0** |
| 16 | 192 | 4.43 | 5.32 | 7.5 |

Cap = 1.15 x upper bound + 1.20, rounded up to 0.5. The 1.15 is a margin; the
1.20 is the existing admission reserve (each attempt reserves the 1M-token worst
case, 1.20 USD, and is admitted only while recorded spend is at most cap minus
1.20, REAL-JR section 8), which makes the binding limit the cap, not the expected
spend. The cap is the operator's setting (`ARES_MAX_SPEND_USD`), not a design
parameter; the amendment states the value for the actual N.

The confirmatory run uses a **dedicated spend ledger** (outside the work root, as
the existing guard requires), so earlier spend (for example REAL-JR's) does not eat
the cap.

### 10.3 Dev phase

One round (2 v2 arms x 9 cases x 3 repetitions = 54 runs) is about 1.1 USD
(public 0.30, private 0.78). Three rounds are 3.3; the ablation (3 variants x 4
private cases x 3 repetitions, v2 arm only, 36 runs) is 0.9; expected 4.2, upper
bound 5.0. **Dev cap: 7.0 USD** (1.15 x 5.0 + 1.20 = 6.95), on its own ledger. If
the dev cap is reached the freeze happens with the best candidate so far; there
is no top-up from the confirmatory budget.

### 10.4 Launcher rules

A guarded launcher outside the repository (as for REAL-JR) refuses to start if the
worktree is not clean and at the pinned commit, if the amendment is not an
ancestor of that commit, or if `ARES_MAX_SPEND_USD` is below the amendment's cap.
Only `ARES_MAX_SPEND_USD` is read from the env file; the key is never printed.

## 11. Risks and mitigations

| Risk | Mitigation |
|---|---|
| The arm "wins" by stopping early, not by fixing better | The reserve-as-stop view; closing-mode share reported; success still needs `strict_fix` from the executed oracle. |
| Tuning on exposed cases overfits | Confirmatory set is fresh and disjoint (lint); gate is about efficiency mechanics; no change after the first result. |
| The guard blocks a legitimate re-run | Conservative epoch (any non-read-only call resets), timeouts exempt, internal errors fail open, hits counted and reviewed in dev. |
| The graph over-matches by name and misleads | Results marked `approximate`; the model still reads the code; `resolved_elsewhere` requires the index relation AND a changed hunk, else the honest alternatives. |
| The index leaks case knowledge | Workspace-only input, import test, determinism and "oracle file outside workspace" tests, no-leak review by the Validator. |
| Prompt asks to distrust a report that is right | Report type recorded per case; effect read by type if more than one. |
| Another session's uncommitted edits reach the run | Scored runs execute from a clean pinned worktree (REAL-JR practice). |
| Too few fresh cases | Minimum N = 12 for a claim; below that the study is declared descriptive in the amendment. |

## 12. Open questions

1. `add-blue-collateral-metrics` is not in the repository. Confirm its scope (we
   assume footprint and side-effect metrics only) so the two stay disjoint.
2. Reserve size N = 4 and token multiplier 3: starting values, tuned in dev. Is
   the diagnosis's "reserve 3" preferred as the initial value?
3. The family rule is specified from inferred (duration-based) evidence. Task 0.2
   may show the failures are not instant or not identical; the rule is then
   changed before dev.
4. Is a pinned tree-sitter optional extra acceptable for the C#, TypeScript and
   Java extractors, or must the graph stay stdlib-only (Python `ast` plus
   lexical taggers, marked approximate)?
5. Should repeated guard hits (K = 3) while holding a diff also trigger closing
   mode? Not adopted here; wanted for a v2.1?
6. How many of the fresh cases carry accurate (not junior) reports? If none, the
   v2 prompt's "distrust the report" framing is untested on accurate reports.
7. The freeze gate values (25% stops, 30 mean calls) are proposed, not derived;
   confirm or replace at review.
8. Verdict value for the harness fallback submit: `fixed` with a non-empty diff
   is "the best held diff", not a claim of correctness. Acceptable, or add a
   distinct verdict? (It would touch the shared verdict enum, so it is avoided.)
