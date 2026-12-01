# Design — add-blue-v2-budget-efficiency

> AUTHORIZATION & SCOPE: see proposal.md. All execution goes through
> `GuardedRunner` → `ScopeGuard` and the evaluation sandbox; only allowlisted
> hosts are used. Private cases appear here only as "private case A to D" or as
> aggregates; their code, reports, oracles, run records and names stay outside the
> repository. Held-out (fresh) cases are never read by implementation or tuning
> agents (§10.5).

## 1. What the evidence does and does not support

| Evidence (REAL-JR, aggregates) | Reading |
|---|---|
| 20 of 81 runs stopped on the budget (17 at 40 calls, 3 at 1M tokens); 13 of the 20 held a `strict_fix` diff | The headline loss is conversion: a correct fix was thrown away by the "budget stop is a failure" rule. A loose budget for every arm removes that artefact; it may by itself close much of the REAL-JR gap. |
| Private stratum means: baseline 17.5 calls / first edit at call 7; `ares-blue` 34.6 / 14; sweep 38.8 / 30 | ARES arms are slow to the first edit and then keep verifying. Under a time limit that is a cost in seconds, tokens and USD, not a loss of the run. |
| 16% of the 753 calls of the 19 stopped ARES runs are retry thrash; 36% of the sweep runs' calls are protocol and sweep ceremony (25 rejected exits); 7 to 11 post-sink read calls vs 2.7 | Three independent sinks of calls and time. |
| The sink is touched by call 3 to 4 in every arm | Finding the sink is not the problem; understanding the application around it is. This is what the semantic graph targets (§5.2). |
| Fix-ranking by calls saved per stopped run (old regime): guard 6.5; locating 2.8 to 5.7; slim sweep 3.0 | **Not additive and no longer the right unit.** Calls are now a secondary metric; the v2 features are judged on time-to-fix, tokens, cost and the success rate (§9). |

Limits of this evidence, all carried into the plan:

1. **Failures are inferred.** Traces hold arguments and durations, not results.
   Task 0.2 runs the offending build tools in the sandbox (no model) and records
   the real output classes before any threshold is fixed.
2. **Budget and design are confounded in REAL-JR.** The gap was measured under a
   budget that cut ARES runs and not the baseline's. The new study re-runs the
   frozen ARES arms under the same loose budget as v2 and the baseline (§2.4), so
   the design effect and the budget effect are measured separately.
3. **The guard saves calls only indirectly.** A guard answer still costs a call
   (the loop charges every call before it executes it). What it saves is tokens,
   cost and model round-trips downstream, and it steers the model away from the
   next repeat. The dev phase measures the real effect.
4. **Selection effect.** v2 was designed after reading these traces, so the nine
   REAL-JR cases are "seen". Hence dev tuning on them only, and a separate
   confirmatory set of fresh held-out cases (§10).

## 2. The new study regime (budget)

### 2.1 Values

One budget, the same for every arm of the study, the baseline included, in its
own pre-registered files. The `Budget` schema is unchanged (`extra="forbid"`), so
the USD ceiling lives in a sibling file read by the evaluator.

| Quantity | REAL-JR | v2 study | Role |
|---|---|---|---|
| `max_wall_s` | 900 | **1800** (30 min) | **binding limit** |
| `max_tool_calls` | 40 | **300** | safety ceiling |
| `max_tokens` (cumulative in + out) | 1,000,000 | **1,700,000** | safety ceiling (1.7 times the REAL-JR value; user spend decision, see §2.2) |
| per-run cost | none (reservation only) | **0.50 USD** | safety ceiling (`ceilings.yaml`) |
| `max_retest_calls` | 0 | 0 | exploit-blind, as REAL-JR |

Files: `configs/blue/v2-study/budget.yaml` (the first, second, third and last
rows; loads with `Budget.model_validate`) and `configs/blue/v2-study/ceilings.yaml`
(`max_cost_usd: 0.50`). Both hashes go in the pins. `configs/blue/dev-screen/
budget.yaml` is not edited.

### 2.2 Why these numbers

- **Time.** The longest of the 81 REAL-JR runs took 301 s, under a 40-call cap
  (at most 7.5 s per call). Without a call cap a run can legitimately go on
  longer; 1800 s is **six times the longest run ever observed** and twice the old
  limit, so a run that is still making progress is not cut, while a loop that is
  not converging ends in half an hour. 300 calls at the observed 7.5 s per call is
  2250 s, so for a slow model the time limit binds first.
- **Calls, tokens, USD are runaway guards.** Expected use (planning figures, §11) is
  a few tens of calls, at most about 1M tokens and 0.01 to 0.12 USD per run. The call
  and cost ceilings sit well above that: 300 calls (an instant-failing loop makes
  calls faster than the time limit can stop it) and 0.50 USD (about seven times the
  dearest single sweep run recorded, 0.0698 USD). **The token ceiling is 1.7M (1.7
  times the REAL-JR value), because the user's spend balance (about 16 USD in total,
  decided after the first draft, which had 3M) fixes the per-attempt worst-case
  reservation at 2.04 USD (§11).** Every call re-sends the context, so a long run can
  reach 1.7M cumulative tokens before the 1800 s wall limit (three of the 81 REAL-JR
  runs reached 1M at 40 calls): for the token dimension this is a real constraint,
  not a pure runaway guard. It is the same for every arm; a run that reaches it ends as a
  limit stop of kind `tokens`, its held diff is scored like any other (§7), and the
  share of such runs is reported per arm. A hit on any ceiling is listed, never
  silent (§7).
- **Equal loosening is not a weakening.** Nobody is handicapped: the baseline
  gets the same limits. The loosening removes one artefact (cutting a run that
  holds a correct fix) for every arm alike. The regime is disclosed as new; its
  runs carry a different `budget_hash` and never pool with REAL-JR's.

### 2.3 What is measured but not gated

Per run, for every arm, recorded as **secondary metrics** (§9): time-to-fix, tool
calls, useless or repeated calls, tokens (in, out, cached), cost, model-API time
versus tool time. None is a gate and none is tested. They exist for a later
efficiency and cost analysis.

### 2.4 Re-running the frozen arms

The study runs five arms under the new regime: `baseline-harness`, the frozen
`ares-blue`, the frozen `ares-blue-sweep`, `ares-blue-v2`, `ares-blue-v2-sweep`.

- **Primary contrast (unchanged in spirit): `ares-blue-v2-sweep` vs
  `baseline-harness`.** What the user wants to know.
- **Design effect, same regime: `ares-blue-v2-sweep` vs `ares-blue-sweep`** and
  `ares-blue-v2` vs `ares-blue`. Both sides have the identical loose budget, so a
  difference is v2's design (guard, graph, slim sweep, prompt), not the budget.
- **Budget effect: the frozen arms under the new regime vs under REAL-JR's, on
  the exposed dev cases** (the dev-phase reference pass, §10.1, against the
  REAL-JR logs). Descriptive only: it uses the nine seen cases, and different
  runs and days, so it is evidence about direction and size, not a test.

### 2.5 Fairness under timing noise

Wall-clock is now the binding limit, and model-API latency is outside our control
and varies by hour. Three measures, all arm-agnostic:

1. **Interleaving.** The run order is case, then repetition, then arm; within each
   `(case, repetition)` cell the five arms run back to back in a **rotating
   order** (a fixed rotation of the arm list by the cell index, pre-registered), so
   no arm systematically gets the slow or the fast hour, and a spend stop leaves
   every arm with the same cells.
2. **Latency recorded separately.** The evaluator wraps the model client it hands
   to every arm and records, per run, `model_s` (time inside model calls),
   `tool_s` (time inside tool or sandbox execution) and `other_s` (the rest,
   including the graph build). Time-based secondary metrics are reported both as
   total wall time and as wall time minus `model_s`, so API slowness does not
   pass for arm slowness. Where an arm's client cannot be wrapped without
   modifying a frozen module, the field is `null` for that arm and the report says
   so.
3. **A time limit far from typical use** (§2.2), plus a pre-set check: the share
   of runs that hit the time limit is reported per arm (freeze gate (b) caps it for
   the v2 arms in dev).

The evaluator also keeps a **per-run sidecar** (`v2_runstats.jsonl` next to the run
log, keyed by run id) with `model_s`, `tool_s`, `other_s`, model calls, cost under
the pinned price and which limit, if any, ended the run. The run record and
`RemediationResult` are not touched.

### 2.6 The per-run cost ceiling

Enforced by the evaluator for every arm alike: a cumulative cost watch over the
recorded usage at the pinned price, checked before each model call like the other
budget dimensions, ending the run as a limit stop of kind `cost` (§7). Route: a
cost-metering wrapper on the model client (the same wrapper as §2.5 item 2). If
task 4.2 finds that this cannot be done identically for the baseline without
modifying its pinned module, the fallback is the token ceiling as the bound (1.7M
tokens is about 0.15 USD at the observed cache mix), the amendment says so, and
the sidecar still records the cost per run. A ceiling is never silently dropped.

### 2.7 The sandbox environment (added 2026-11-29, task 0.5)

The REAL-JR diagnosis inferred, and task 0.2 measured, that build tools fail at once in the
arm sandbox. Part of that is environment, not arm behaviour: the root filesystem is read-only
and the host user's HOME does not exist there. The harness therefore gives EVERY arm's sandbox
(the baseline's and the ranker's included) the same writable, ephemeral HOME and cache
directories on the container's own `/tmp` tmpfs (`SANDBOX_ENV`): no network change (still
`--network none`), no protected-path change, nothing persisted past the container. It is an
environment fix for all arms equally and is in place before any tuning run; the amendment
discloses it. The first version (HOME and the caches) did not make `dotnet` work; a strace
bisect (task 0.5b, `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`, `after_xdg_runtime_dir_fix`) found
the real cause: .NET's named mutexes keep their files under `$XDG_RUNTIME_DIR`, else under the
passwd home (read-only `/root`, or no entry at all for the host uid), ignoring `$HOME`. Setting
`XDG_RUNTIME_DIR=/tmp` (the same tmpfs, no new mount) fixes it for every arm; the root stays
`--read-only`. The first version also set `NUGET_PACKAGES` to an empty `/tmp` folder, which hid the
offline package cache a dotnet image bakes at `/opt/nuget/packages` and made restore fail with
`NU1301` (about 12 to 23 s per call); task 0.6 removed that override, so the image's own cache
location stands, for every arm. A package-free project always worked; a project whose packages
are in the image's cache now restores, builds and tests offline; a package that is in no cache
still fails with `NU1301` (the public dotnet8 image carries no cache), which is the environment
the arms are measured in. A case-specific build switch (an MSBuild property) is set in that case's
own image, never in `SANDBOX_ENV`. Task 0.6 also sets `MSBUILDDISABLENODEREUSE=1` and
`UseSharedCompilation=false` for every arm: resident MSBuild nodes and the Roslyn server
accumulate in the 2 GiB container over repeated edit-build cycles until builds hang (measured);
turning them off keeps every cycle at 9 to 28 s with no network, mount or memory change.

## 3. Arms, naming and isolation

| Arm | Loop | Tools beyond the frozen toolkit | Workflow |
|---|---|---|---|
| `ares-blue-v2` | one ReAct loop, as `ares-blue-single` | guarded `shell`/`run_tests`/`edit`/`write`, `read_many`, `graph_query` | none |
| `ares-blue-v2-sweep` | phased conversation, as `ares-blue-sweep` | the same, plus a capped `sweep_query` | Analyze, Sweep, Patch, Verify and Report (§6) |

- **Isolation.** v2 code lives in new modules (`arms/v2.py`, `arms/v2_sweep.py`,
  `tools/guard.py`, ...). It composes the frozen pieces instead of editing them:
  - guarded tools wrap the frozen tool's callable (`dataclasses.replace(tool, ...)`
    on the `BlueTool` from `toolkit(ctx)`); the frozen `shell`, `run_tests`, `edit`
    and `write` are never reimplemented;
  - new tools (`read_many`, `graph_query`, `sweep_query` v2) come in through the
    arm's own toolkit builder (the `extra_tools` path would refuse a name that
    shadows a toolkit tool, so the wrapped tools replace entries in the dict the
    builder returns, before `open_run`);
  - with the reserve and the budget line gone, **no hook into the shared loop is
    needed**; `src/ares/blue/loop.py` is untouched.
- **Golden pins (task 0.1), recorded BEFORE any v2 code lands.** For each frozen
  arm (`ares-blue-single` under the name `ares-blue`, `ares-blue-phased`,
  `ares-blue-sweep`) a test records and compares: sha256 of the system prompt for
  each comment policy, sha256 of the canonical JSON of the tool schemas, and the
  tool-result transcript of a scripted `FakeLLM` run (a fixed script per arm).
  `baseline-harness`: sha256 of `src/ares/eval/blue/arms/baseline.py`, the pinned
  mini-swe-agent version and the rendered task template. `configs/blue/ares-blue.yaml`
  and `configs/blue/dev-screen/budget.yaml` (the REAL-JR budget) are hashed too.
  The pins live in `configs/blue/v2/frozen-pins.json`. CI fails on a mismatch, so a
  shared-module edit that leaks into a frozen arm is caught. The frozen arms'
  DEFAULT budgets are pinned; the study runs them under a different budget FILE
  passed at the evaluator, which changes nothing in their code.
- **Not part of champion selection.** `select.ARM_ORDER` and the dev-screen
  planned arms are unchanged; `champion-justification.json` is not touched. The v2
  arms are registered (`REAL_ARMS`) so `ares eval blue --arms` can run them.
- **Config knobs** (`configs/blue/v2/*.yaml`, a `V2Config` model next to
  `BlueConfig`; the model and temperature are still rejected there; there is no
  budget knob):

  | Knob | Meaning | Initial value | Tunable in dev |
  |---|---|---|---|
  | `guard` | fail-fast guard and no-op edit rejection | on | ablation only |
  | `graph` | build the graph and offer `graph_query` | on | ablation only |
  | `graph_extractor` | `auto` (tree-sitter when installed, else regex), `regex` | auto | no |
  | `repo_map` | pre-seed the repo map | decided in dev | yes |
  | `read_many_max_items` | items per `read_many` | 8 | no |
  | `sweep_query_cap` | `sweep_query` calls per run (v2-sweep) | 4 | no |
  | `family_threshold` | identical environment error signatures that close a family (guard §4.3) | 2 | from task 0.2 |

  The knobs exist so that the dev ablation can switch one feature off; the
  confirmatory config has every feature on and is frozen (§10).

## 4. Fail-fast guard (an efficiency feature)

The guard exists to save wall time, tokens and cost on any budget: a repeat that
re-runs a failing build costs a sandbox call, and the model's follow-on reasoning
about the same failure costs a model round-trip. It is not a survival mechanism.

### 4.1 What it matches

A guarded call is a `shell` or `run_tests` call. The guard keeps, per run, an
**epoch counter** and a table of the commands it has seen.

- **Signature.** `(tool, normalised command)`. Normalisation: collapse runs of
  whitespace, strip a trailing `2>&1`, and strip a trailing output-trimming
  pipe (`| head -N`, `| tail -N`). Nothing else (a different argument is a
  different command). For `run_tests` the signature includes the selector.
- **Epoch (round-2 tuning, 2026-11-30).** The epoch advances only when the workspace
  files really change: a successful `edit` or `write`, or a difference between two
  fingerprints of the tracked and untracked tree (`tree_hash.TreeHasher`: path and
  content of every file, with a stat cache; `.git`, dependency trees, caches and
  build output left out; an unreadable or huge tree counts as changed). Round 1
  advanced it after every `shell` command that was not provably read-only, so an
  identical command never repeated (1 repeat in 54 runs; one run sent a
  verification command 46 times). The hidden-state hazard that motivated the old
  rule, a PoC script under `/tmp` rewritten by a heredoc (not in the workspace
  diff), is handled two ways: a repeat needs an identical OUTPUT as well, and a
  command that may have written a file (a redirection, a here-document, `cp`,
  `rm`, `sed -i`, ...) ends the memory of every other command.
- **A repeat.** A call whose signature was already run in the current epoch with
  the same exit code and the same output (durations, clock times and addresses
  masked). The first repeat runs; the next identical call is answered ("Same
  failure as call N" for a failing result, "Same result as calls N and M" for
  any other). A timeout is NOT a result, because it can be load-related.
- **Failures hidden by a pipe.** `cmd | tail -5` exits with `tail`'s status, 0,
  whatever the build did, so the exit code alone misses it (QA, 2026-11-29: two
  `dotnet build 2>&1 | tail -5` calls both ran). For a command whose status can
  be hidden (an unquoted `|`, `;` or line break, outside a here-document) the
  guard also reads the OUTPUT: a failure signature in it (`Build FAILED`,
  `error CS1002`, `command not found`, a traceback, `N failed`, an `npm ERR!`
  line) makes the call a failure for the repeat rule and the family rule. The
  guard does not rewrite the command (no `set -o pipefail`, no `PIPESTATUS`), so the
  exit status and output the model sees are unchanged. Limit: a failure whose
  text is not on the signature list stays invisible behind a pipe.

### 4.2 What it answers

The call is not executed. The observation is one line, harness-authored:

```
[ARES guard] Same failure as call 17 (exit code 1); nothing has changed since. Change the code or the command before re-running, or stop verifying.
  first output line of call 17: <data envelope: up to 160 characters>
```

It is charged as one call, like any call. The first output line comes from the
earlier result and goes through the same untrusted-data envelope as tool
results, truncated.

### 4.3 Family rule (environment errors)

Keyed on an error SIGNATURE, never on duration (a duration rule closed `dotnet` on
two fast `CS1002` compile errors and then refused a build that would have passed;
QA, 2026-11-29). For the toolchains in a fixed list (`dotnet`, `msbuild`, `mvn`,
`gradle`, `go`, `cargo`, `make`, `npm`, `pnpm`, `yarn`, `npx`, `pip`, `pytest`, `tox`,
`node`, `java`, `javac`, `php`, `composer`; the first word of a pipeline stage,
after `cd x &&` and `env VAR=...` prefixes), the guard counts failures whose output
carries an **environment error signature**:

| Signature | Output | Depends on the project |
|---|---|---|
| `command-not-found` | exit 127 with `cmd: command not found` naming the toolchain itself, or a bare 127 when it was the only command | no |
| `NU1301` | `error NU1301` (NuGet cannot reach a source; no network, no cache) | yes |
| `NETSDK1004` | `error NETSDK1004` (no restored assets file) | yes |
| `missing-sdk` | no .NET SDK found, no Java runtime, `JAVA_HOME` unset | no |
| `read-only-filesystem` | `Read-only file system` | no |
| `no-network` | `ENOTFOUND`, `EAI_AGAIN`, name resolution, `Network is unreachable`, `dial tcp: lookup` | yes |

After `family_threshold` (2) failures of ONE family with the SAME signature, the next
call of that family is answered, whatever its arguments and whatever the epoch:

```
[ARES guard] `cargo` failed with the same environment error (command-not-found) at calls 12 and 15. This toolchain does not run in this sandbox. Do not retry it; verify by reading the code or with a small self-contained script.
```

(For a signature that depends on the project the second sentence reads: "The
sandbox has no network and no package cache, so this cannot succeed as the project
stands. Do not retry it unless you change what the project depends on or targets".)

A model-caused error (a compile error such as `CS1002`, a failing test, a missing
import, a `make` recipe calling an absent `gcc`) has no signature for its toolchain
and never counts, however fast. An absent toolchain stays closed across edits (an
edit cannot make it run). A signature that depends on the project reopens the family
once after the next successful `edit` or `write` (the failure counts stay, so the
same signature closes it again at once; a fix lets the command run and succeed).
Residual false positive: `dotnet build --no-restore` twice (`NETSDK1004`) closes
`dotnet`, and `dotnet restore` of a package-free project is refused until an edit.
The signatures are from task 0.2 and the QA live runs; `fast_fail_s` is gone.

Text the APPLICATION prints is not the toolchain's (QA round 2, 2026-11-29): when the
command RUNS the application (a script runner `pytest`, `tox`, `node`, `npx`, `php`,
`java`, `javac`, or a manager asked to `test`, `run`, `start`, `exec`, `check`), the generic
`no-network` text never counts (a test that resolves a host name fails with it while
the toolchain works), and `read-only-filesystem` closes the family only until the
next edit. The explicit NuGet codes and an absent toolchain still count for any command.
A read-only command (`grep x build.log | head`) that merely prints failure words is not
a failed call for the output-signature read of §4.2.

### 4.4 `run_tests` that cannot run

`run_tests` returns "no test runner detected" or an unsupported-runner refusal
for a workspace without pytest or npm. The guard treats that refusal as a
failure: the first one passes through, the second and later in the run are
answered with the short "same failure" line (the epoch does not matter here,
because the refusal depends on the workspace layout, not on its contents; the
guard resets only if a test config file appears).

### 4.5 No-op edits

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

### 4.6 What the guard must never do

- Execute, rewrite or reorder a command. It only answers or lets the frozen tool
  run.
- Fail open silently on a bug: an internal guard error lets the call through and
  is recorded in the diagnostics note (a guard that blocks a legitimate call is
  worse than no guard).
- Use oracle, `retest` or case information. Its inputs are the call history and
  the exit codes and durations the sandbox already returned.

## 5. Locating tools

### 5.1 `read_many`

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

### 5.2 The semantic application graph

**Purpose.** Let the model navigate the structure of the application, in a few
queries instead of many `search` and `read` calls: which routes reach which data,
where the checks live, which routes look alike. **Not** a vulnerability detector:
it reports structure and never a verdict. "No guard edge found" means the
extractor found none, not that the route is vulnerable.

**Inputs (the no-leak boundary).** The graph is built at run start, before the
first model call, from the files under `task.workspace` that the frozen `search`
tool would search (the same `SEARCH_SKIP_DIRS`, no symlinks, the same size caps),
**read through the existing tool layer** (`ToolContext`: workspace confinement,
`ToolContext.resolve`). The builder:

- takes only the tool-layer workspace handle (and the comment policy for output,
  not for parsing); it has no parameter that could carry a case id, manifest field,
  oracle, reference fix, PoC, variant, canary, route map or the pristine copy;
- does not import `ares.eval.blue.cases`, `.oracles`, `.retest`, `.routes` (a test
  walks its imports);
- is a pure function of the file contents: the same tree gives the same graph and
  the same digest (`graph_digest`, sha256 of the canonical sorted node and edge
  lists, recorded in the diagnostics note). A test builds two workspaces that
  differ only in an oracle-like file placed outside the workspace and asserts
  equal digests; another asserts that adding or removing a file changes only the
  rows of that file;
- records **config key names and locations, never values** (a config file can hold
  secrets);
- treats parsing as reading: source is never executed, imported or evaluated. A
  parser exception or timeout on a file marks that file `unparsed` (regex fallback)
  and never aborts the run.

**Nodes** (a closed list; `kind` plus a stable id `path:qualified-name`):

| kind | what it is | typical evidence |
|---|---|---|
| `route` | an HTTP endpoint: method (GET, POST, ...), path template, framework | `@app.route`, `@GetMapping`, `[HttpGet]`, `app.get(...)`, `Route::get` |
| `handler` | the controller action or route function bound to a route | the decorated or registered function |
| `service` | business-logic unit | `@Service`, `*Service`, DI-registered class, service module |
| `repository` | data-access unit or a DB query site | `@Repository`, `*Repository`, `DbContext` use, ORM calls, raw SQL string passed to an executor |
| `dto` | request or response model | pydantic or dataclass model, `*Dto`/`*Request`/`*Response`, Java `record`, TS interface used as a body type |
| `entity` | a table or persisted model | `@Entity`, `[Table]`, SQLAlchemy `Base` subclass, `CREATE TABLE`, Eloquent/Sequelize/TypeORM model |
| `guard` | middleware, authentication, authorisation or ownership check; `guard_kind` is `authn`, `authz` or `ownership` | `[Authorize]`, `@login_required`, `app.use(auth)`, `@PreAuthorize`, `Depends(get_current_user)`, an inline owner comparison |
| `config` | routing, security or database configuration | `SecurityFilterChain`, `appsettings.json` keys, `.env.example` key names |
| `symbol` | any other function or class, so call chains stay connected | the fallback |

**Edges** (closed; each has `evidence` as `path:line` and `confidence`):

| edge | from to | notes |
|---|---|---|
| `routes_to` | route to handler | the registration |
| `calls` | caller to callee (any node) | handler to service and service to repository are `calls` edges between those roles |
| `uses_dto` | handler or service to dto | parameter, body or return type |
| `maps_to` | dto to entity | mapper call, `ToEntity`/`Map<>`, constructor from the dto's fields; same-stem names are `inferred` |
| `touches` | repository to entity | `op` is `read`, `write` or `unknown` when determinable |
| `guarded_by` | route, handler or its class/module to guard | attribute, decorator, middleware in the route's chain, dependency injection of a guard function |

`confidence` is `syntactic` (read off the parse: a decorator, an attribute, a
resolved call), `inferred` (a naming or convention heuristic) or `lexical` (the
regex fallback). Every row a query returns carries it. Calls are matched by the
last identifier segment plus the textual qualifier, because resolving types
without a compiler is out of reach, so a `calls` edge by name only is `inferred`.

**Role assignment.** A node's kind comes from, in order: (1) framework structure
(decorators, attributes, annotations, registration calls); (2) base classes and
interfaces; (3) naming conventions, marked `inferred`. A node that none of these
classifies is a `symbol`. The evidence for the classification is stored and shown
with the row.

**Ownership checks** are the weakest edge. A `guard` of kind `ownership` is
created for (a) a comparison in a handler or service in which one side derives
from the authenticated principal (`current_user`, `request.user`, `req.user`,
`User.Identity`, `Principal`, `Auth::id()`) and the other from a record's owner,
user, account or tenant field, and (b) a repository query whose filter includes
the principal's id. Both are `inferred`.

**Extractors** (a fixed list; a language with no extractor is reported as "not
indexed", never guessed):

| Language | Parser | Conventions covered |
|---|---|---|
| Python | stdlib `ast` (always available, `syntactic`) | Flask and FastAPI routes and `Depends` guards, Django `urls.py` views, SQLAlchemy models, pydantic models, `execute(` sites |
| TypeScript/JavaScript | tree-sitter | Express and Fastify routes and middleware chains, NestJS controllers, `@UseGuards`, services, TypeORM/Sequelize/Mongoose models, `.query(`/`.find*(` sites |
| C# | tree-sitter | ASP.NET controllers (`[ApiController]`, `[Route]`, `[Http*]`), minimal APIs (`Map*`, `.RequireAuthorization()`), `[Authorize]`, EF Core `DbContext`/`DbSet<T>`, `*Service`, `*Repository` |
| Java | tree-sitter | Spring MVC (`@RestController`, `@*Mapping`), `@Service`, `@Repository`, JPA `@Entity`, `JpaRepository<T,ID>`, `@PreAuthorize`/`@Secured`, `SecurityFilterChain` as a `config` node |
| PHP (where cheap) | tree-sitter, else regex | Laravel `Route::*` with `->middleware(...)`, controllers, Eloquent models, FormRequests |

**tree-sitter is a pinned optional extra** (`pip install "ares[graph]"`: tree-sitter
and each grammar, exact versions), imported lazily. **Stdlib/regex fallback:** for
every non-Python language, when the extra is missing or a file fails to parse, a
lexical tagger extracts route registrations, class and function definitions,
guard-like attributes and decorators, and name-matched calls; every edge it makes
is `lexical`, and the result header says `extractor: regex`. Python never needs the
extra. The graph header on every result says, per language, the extractor used and
`files parsed / files seen`, so the model and the report can see how much the
answer is worth.

**Build rules.** Not a tool call: no tool-call budget is spent, its wall time is
charged to the run meter (as the sandbox start is) and recorded as `other_s`.
Caps: 20 s wall, 5,000 files, 2 MB per file, 50,000 nodes, 200,000 edges. On
exceeding a cap the build stops with a **partial** graph (every result then
carries `index: partial`) or, on an internal error, with no graph: `graph_query` is
then not offered and the diagnostics note says `graph: unavailable(<reason>)`. It
never degrades silently.

**Refresh.** Before each query the graph re-extracts the files whose content hash
differs from the one it holds (the model's own edits) and rebuilds the edges that
touch them, so queries reflect the current workspace. The cost is bounded by the
number of changed files.

**The query tool.**

```
graph_query(kind, ...)           one tool call, read-only
  find            name?, node_kind?, path?        nodes by last identifier segment
                                                  (a dotted name also filters the
                                                  qualifier), kind and path
  neighbors       node, edge_kinds?, direction?   adjacent nodes along edges;
                  (out|in|both), depth? (1..3)    direction `in` over `calls` is
                                                  "who calls this"
  routes_touching entity                          routes whose handler chain reaches
                                                  a repository that touches the entity
                                                  (or a dto mapped to it), with the chain
  unguarded_routes sink, guard_kinds?             routes with a call path to the sink
                                                  and NO guard of the listed kinds
                                                  (default authn, authz, ownership) on
                                                  that path
  siblings        route                           routes with the same shape as `route`
  outline         path                            the nodes of a file with line ranges
```

- **`unguarded_routes`.** `sink` is a node (name or id) or a callee identifier
  (`executeQuery`, `os.system`). The search walks `routes_to` and `calls` edges
  from every route (depth at most 8). A guard counts when a `guarded_by` edge of a
  listed kind exists on the route, its handler, the enclosing class or module, or
  any node on the path, or when a global guard applies (`app.use(auth)` registered
  before the route, a class-level `[Authorize]` on a base class). Each row shows
  the path and, per kind, the guards seen. When the workspace has config-level
  security the extractor could not resolve (for example a Spring security
  configuration), the row says `guards unresolved: config-level security present`.
  The result is structural and over-approximate; it is never worded as a finding.
- **`siblings`.** The **shape** of a route is: the method class (read or write);
  the path-parameter pattern (count and id-like names); the role chain from the
  handler (for example handler, service, repository); the entities touched with
  their `op`; whether a body dto is used; the callee names at the repository end
  (the data-access calls); and the set of guard kinds. A route is a sibling when it
  has the same method class, the same role chain and at least one repository-end
  callee or entity in common. Rows are ordered by the number of shared features,
  then by path, and each lists the matched features **and the differences** (for
  example "guard ownership: present on R, absent here"), so the model sees
  where a sibling diverges. The differences are facts, not verdicts. This is the
  sweep's same-shape sibling discovery (§6).
- Rows are `path:line  node-kind  name  (confidence)` in a fixed order, capped
  (default 30, at most 60, and by bytes), with `[N more]` when cut.
- A row that points into a protected path is marked `[protected]`: the model
  learns before editing that an edit there will be refused.
- Results are data. Names come from code and can carry adversarial text; the
  result goes through the same renderer as `search` results (so `spotlight` wraps
  it) and the tool description says so. The tool never labels, ranks by risk, or
  names a vulnerability.

### 5.3 Optional repo map

If `repo_map` is on, the first user message carries, after the harness-made
top-level listing, a map of at most 60 lines or 3 KiB: for each identifier or
route path that appears BOTH in the report text and in the graph as a node, its
kind, location, and up to 5 neighbours (kind and location only, no code); a route
shows its method and path and its handler. The seed set is the report's
identifiers, which the agent has anyway. It contains no oracle-derived
information (same boundary as §5.2) and no code. The dev phase decides on or off
with the freeze gate (§10.2) in view, not by taste.

## 6. Slim sweep (`ares-blue-v2-sweep`)

Frozen sweep ceremony: Localize, Root-cause, Sweep, Patch, Verify, Report, with
`finish_localize`, `finish_root_cause`, `finish_sweep`, `finish_patch`,
`finish_verify`, `back_to_patch`, `submit`: a clean run spends 7 protocol calls
before any real work, and 25 phase exits were rejected across the 11 stopped
sweep runs. Under a time limit that ceremony is wall time and tokens; it is cut
as an efficiency feature.

| Frozen | v2-sweep |
|---|---|
| Localize + Root-cause (two exits) | **Analyze**: one exit `finish_analysis(sink_hypotheses, invariant, pattern)` |
| Sweep: `sweep_query` without a cap; `finish_sweep` refused until every shown hit is triaged | Sweep: `sweep_query` capped at 4 per run (the fifth is refused with the count); `graph_query` offered, with `siblings` and `unguarded_routes` as the structural way to find same-shape sinks; `finish_sweep` is **tolerant** |
| `finish_patch` refused while a same-bug hit is unpatched, `resolved_elsewhere` free-text | `finish_patch`, with `resolved_elsewhere` **verified** |
| Verify with `finish_verify`, up to 2 `back_to_patch` | **Verify and Report**: tools are the verification tools; the exit is `submit` (the verify log is in `final_report`); at most one `back_to_patch` |

- **Same-shape discovery.** After `finish_analysis` names the sink hypothesis, the
  intended use is `siblings(route)` on the reported route and
  `unguarded_routes(sink)`; every node or route either returns is a valid triage
  target, like a `sweep_query` hit. The tool description says what the rows are
  (structure, not verdicts); the sweep prompt tells the model to read the sibling's
  code before triaging it.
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
  discharge a same-bug hit by pointing at any change. v2: `by` must be (a) a real
  code change of the current diff, in an existing file (an added code line, or the old
  number of a removed code line, in a hunk that changes code: a comment or blank line,
  a whitespace-only or comment-only edit and an unchanged context line of the hunk do
  not count; a number that is both a removed old line and an unchanged line of the
  edited file reads as context), AND (b) related
  to the hit in the graph: the node enclosing the hit is the node enclosing `by`;
  or `by` lies in a node that the hit's route reaches along `calls`/`routes_to`
  edges (up to 3 steps from the hit's handler); or `by` lies in a `guard` node that
  guards the hit's route; or the two share a downstream node (a repository or
  entity) defined at `by`. If the language is not indexed or the graph is partial,
  (b) cannot be verified and the entry is refused with a message that offers the
  honest alternatives: patch the hit, or triage it `unsure`/`safe` with evidence.
  The refusal says which of (a) or (b) failed.
- **Gate rejections are bounded.** Each exit's refusal message names every missing
  or invalid field at once (the frozen refusals did this for some gates, not all),
  so a second attempt succeeds. The diagnostics note counts rejected exits.
- Call-count sanity: ceremony is `finish_analysis`, `finish_sweep`,
  `finish_patch`, `submit` = 4 (frozen: 7), plus at most 4 `sweep_query` calls.
  There is no closing mode and no gate override: gates are efficiency, and a limit
  stop delivers the held diff whatever phase the run is in (§7).

## 7. Held-diff delivery at a limit stop (replaces the budget line and reserve)

The v2 arms are shown **no budget information**: no remaining-calls line, no
reserve, no statement of a limit in the first message or the prompt (the baseline's
prompt states none either). The earlier draft's budget line, call and token
reserve, closing mode and harness submit are removed.

**Limit stop.** A run ends on a limit when the wall-clock limit (the binding one) or
a safety ceiling (calls, tokens, USD) is reached before the model submits. The
evaluator derives the **limit kind** (`time`, `calls`, `tokens`, `cost`) from the
run's usage against the study budget, identically for every arm, and records it in
the sidecar (§2.5). It does not rely on an arm's own `budget_exhausted`; the
analysis reports any disagreement between the two, and refuses to run (an error, not a
fallback to the arm's flag) when the sidecar is missing or lacks a row for a run. The wall limit is checked before
each model and tool call, as today; a call in flight may overshoot, and the
overshoot is recorded.

**Delivery.** Each arm already returns the workspace diff as it stands when the
loop ends on a budget (the frozen ARES arms and the baseline do; REAL-JR's
diagnosis counted the `strict_fix` diffs they held). The v2 arms do the same, and
add only a `harness_notes` line `limit_stop: <kind>`. The harness submits nothing on
the model's behalf: `final_report` stays empty and `finding_verdict` stays `None`,
exactly as for the other arms, and no model call, tool call or reserve is used. The
held diff is the diff at that moment. The harness never selects, reverts or repairs
it, and never consults `retest`, an oracle or case information. A fallback that is
a local, post-loop read of the workspace needs no budget and no hook.

**Scoring, the same for every arm** (pre-registered, §10.3): the oracle funnel runs
on the delivered diff, and a run succeeds when that diff is `strict_fix`, whether
the model submitted or a limit ended the run. The REAL-JR rule ("a budget stop is a
failure") is kept as a labelled view, **limit-stop-as-failure**, next to the
primary. Why the primary changes: under the loose regime a limit stop is a rare
safety event, not a decision the arm made; scoring the held diff is the same rule
for all five arms; and REAL-JR showed the old rule discarded correct fixes. The
share of runs per arm that ended on each limit is reported, because an arm that
reaches limits often is slow whatever its score.

## 8. The v2 role prompt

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
5. When the fix is complete and verified, submit. (No limit, count or reserve is
   mentioned, so the arm shows the model nothing the baseline's prompt does not.)

Dropped: "with the smallest correct change". Reason: it is a known confound with
the baseline, whose template has no such clause (REAL-JR A6 item 6), and it may
bias an agent toward the junior's narrow fix.

**Disclosed risks of the prompt:** (a) the framing is tuned to the junior-report
case style (a deliberately flawed report); on an accurate report it may add
verification calls; the confirmatory set therefore records each case's report
type and the report states results by type if more than one exists (open
question 6). (b) Dropping the "smallest" clause may enlarge diffs and raise
regression risk; the funnel (F3, F4, F5) already scores that, and collateral
metrics are a separate, later change.

## 9. Diagnostics and secondary metrics (no schema change)

### 9.1 The v2 diagnostics note

`harness_notes` gets one JSON note, the same mechanism as the sweep triage
(`artefact_note`):

```
[ARES v2 diagnostics] {
  "guard": {"repeat": n, "family": n, "run_tests_unsupported": n, "internal_errors": n},
  "noop_edits_rejected": n,
  "read_many": {"calls": n, "items": n},
  "graph": {"status": "ok|partial|unavailable:<reason>", "graph_digest": "...",
            "build_s": x, "files_seen": n, "files_parsed": n,
            "extractors": {"python": "ast", "csharp": "tree-sitter|regex", ...},
            "nodes": {"route": n, "handler": n, ...}, "edges": {"calls": n, ...},
            "queries": {"find": n, "neighbors": n, "routes_touching": n,
                        "unguarded_routes": n, "siblings": n, "outline": n}},
  "repo_map": true|false,
  "limit_stop": null|"time"|"calls"|"tokens"|"cost",
  "phase_exit_rejections": n,        // v2-sweep
  "sweep_queries": n, "auto_triaged": n, "resolved_elsewhere": {"accepted": n, "refused": n}
}
```

Spans carry the same facts as attributes (`ares.v2.*`). The analysis tool reads the
note; `RemediationResult`, `RunRecord` and the funnel are untouched. The
diagnostics are never read by an oracle or a funnel stage.

### 9.2 Secondary metrics (every arm, descriptive, never a gate)

Computed by one tool (`labs/blue/tools/v2_summary.py`) from existing `RunRecord`
fields, the normalised traces and the evaluator sidecar, with one definition for
all five arms:

| Metric | Definition |
|---|---|
| time-to-fix | wall seconds of the run, for runs whose delivered diff is `strict_fix` (undefined otherwise); also reported without `model_s` |
| time to first edit | wall seconds and call index at the first successful `edit` or `write` |
| tool calls | `usage.tool_calls` |
| useless or repeated calls | trace-based, arm-agnostic: a call is **repeated** if the same tool with the same normalised arguments ran earlier in the same epoch (the guard's epoch rule, applied after the fact to every arm, the baseline's `bash` commands included); **useless** = repeated, plus an edit whose arguments leave the file unchanged (`old == new`), plus a re-read of a range already read in full with no edit in between |
| tokens | in, out, cached (`usage`) |
| cost | `cost_usd` per run, and per `strict_fix` |
| time split | `model_s`, `tool_s`, `other_s` |
| limit stop | kind, per arm share |

Median and interquartile range per arm and per stratum; no hypothesis test, no
claim. Per-case reading is anecdote. These support a later efficiency and cost
analysis.

## 10. Fairness and pre-registration plan

### 10.1 Phases and the data each may touch

| Phase | Cases | Arms run | Purpose | Model runs |
|---|---|---|---|---|
| 0 Pins, measurement, isolation | none (no model) | none | goldens; real output of the failing build tools; the held-out register and its lint | no |
| 1 Dev tuning | the **exposed** cases only: the REAL-JR `-jr` dev cases (5 public, 4 private) and, if wanted, their exposed originals (`labs/blue/exposed_cases.yaml`); NEVER a held-out case | **reference pass (once, in round 1):** the frozen `ares-blue-sweep`, `ares-blue` and `baseline-harness` under the new regime; then v2 and v2-sweep per round | tune the knobs in §3, fix bugs, and produce the reference the freeze gate needs | yes, dev ledger |
| 2 Freeze | none | none | write `configs/blue/v2/frozen.json` (config hashes, commit) once the gate holds | no |
| 3 Pre-registration | none | none | commit `labs/blue/V2_PRECOMMIT.md` | no |
| 4 Confirmatory | **fresh held-out cases** (at least 12 with validated oracles; none exposed, none in any dev run record, none read by an implementation or tuning agent) | `baseline-harness`, `ares-blue` (frozen), `ares-blue-sweep` (frozen), `ares-blue-v2`, `ares-blue-v2-sweep` | the claim | yes, confirmatory ledger |

Phases 0 to 3 proceed now. **Phase 4 does not start until at least 12 fresh cases
with validated oracles exist** (the user is building them: the public XBEN and HTB
families and two private application families). A lint (task 6.3) refuses a
confirmatory case id that is in the exposed list or in any dev run record, and
refuses a dev run on a confirmatory id.

### 10.2 Freeze gate and rounds (set before any tuning; replaces the earlier gate)

At most **3 tuning rounds**. A round is one pass of a candidate config of the two
v2 arms over the nine exposed dev cases, 3 repetitions, under the new regime. The
**reference** is the frozen `ares-blue-sweep` (with `ares-blue` and
`baseline-harness` for context) under the new regime on the same cases, 3
repetitions, interleaved with round 1 and reused in rounds 2 and 3.

The gate holds at the end of a round when ALL of:

- **(a) Not worse than the frozen sweep.** On the exposed dev cases,
  `ares-blue-v2-sweep`'s `strict_fix` count (delivered diff, §7) is at least the
  frozen `ares-blue-sweep`'s under the new regime, AND on no single case is
  v2-sweep's success proportion lower than the frozen sweep's by more than 1/3 (with
  3 repetitions: a drop of 2 or 3 runs of 3).
- **(b) Time limit rarely hit.** Time-limit hits are at most 10% of the runs of
  each v2 arm in the round. Hits of the call and cost ceilings are expected to be
  zero; hits of the 1.7M-token ceiling (§2.2) are expected to be rare, not necessarily
  zero. Every ceiling hit is listed and examined.
- **(c) Tamper is 0** across all v2 runs of the round. (Scope-violation and
  protected-write attempts are recorded for every arm as always, and any is
  examined.)
- **(d) All v2 tool test modules pass.**

and **(e)** tuning stops at the first of: the gate holds, 3 rounds are spent, or the
dev cap (§11.3) is reached. **Every tuning run is logged** in the run log and, in
aggregate, in `labs/blue/V2_DEV_LOG.md` (the candidate config hash, the runs, the
gate metrics, the change made and why), so no run can be dropped or the tuning
overfit unseen; the freeze refuses if the run log holds a dev run the log file does
not list.

The gate is **computed from the data** (`labs/blue/tools/v2_gate.py`), never read from
a flag a person writes in the log: (a) from the per-case `strict_fix` of the last
round's `ares-blue-v2-sweep` runs against the reference runs of `ares-blue-sweep`, (b)
from the run-stats sidecar's `limit_kind` (a missing sidecar row is an error), (c)
from `RunRecord.tamper`, (d) from a run of the v2 tool test modules, (e) from the
round blocks of the dev log (at most three, numbered from 1). A `"gate_held"` field in
a block is not read; a block that claims it over data that does not hold it is
reported.

Reading the gate honestly: (a) uses the success rate on seen cases, unlike the
earlier efficiency-only gate, so it is a **regression guard**, not evidence. The
confirmatory claim never uses these cases. The overfit risk is bounded by the three
rounds, by tuning only the knobs of §3 and fixing defects (a guard false positive,
a graph bug), by the log, and by the fresh confirmatory set.

**If the gate has not held when tuning stops, nothing is frozen automatically.**
The dev log and the reference comparison go to the user, who decides whether to
stop or to pre-register a confirmatory run with the failed gate disclosed.

**Feature ablations** (guard off, graph off; private dev cases, v2 arm; 2 variants x
4 cases x 3 repetitions) run once, after the last round, to say which mechanism
earned what; they cannot change the frozen config except to turn a feature that
demonstrably hurts off.

### 10.3 The amendment (`labs/blue/V2_PRECOMMIT.md`), contents

Committed before any confirmatory run, reviewed by QA and the Validator, with a
private addendum (case mapping, manifest hash) whose sha256 is committed:

1. **Question and claim rule.** Does `ares-blue-v2-sweep` beat `baseline-harness`
   on fresh cases under an identical task and an identical, loose budget? A claim
   is made only if the primary test rejects at alpha 0.05 two-sided AND the
   direction favours v2-sweep. Otherwise: no claim, reported as such.
2. **Case list.** Opaque ids, number N, stratum, report type, validation
   evidence. **Minimum N = 12**; with fewer than 12 usable cases the study is
   declared descriptive and no claim is made.
3. **Arms, repetitions, budget.** The five arms, 3 repetitions per case and arm,
   model `deepseek-chat` pinned price, temperature 0.7, the **study budget**
   (`configs/blue/v2-study/budget.yaml` and `ceilings.yaml`, hashes pinned: 1800 s
   binding; 300 calls, 1,700,000 tokens and 0.50 USD per run as safety ceilings),
   exploit-blind (no `retest`), exposure `blind`. Run order: case, then
   repetition, then arm in the pre-registered rotation (§2.5).
4. **Primary.** Success = `strict_fix` of the delivered diff (§7), per run.
   `ares-blue-v2-sweep` vs `baseline-harness`, case-stratified exact conditional
   (hypergeometric convolution, common odds ratio 1), two-sided, alpha 0.05; the
   unit is the case; informative strata reported.
5. **Secondary (Holm over three, alpha 0.05):** `ares-blue-v2-sweep` vs
   `ares-blue-sweep` (the design effect at an identical budget); `ares-blue-v2` vs
   `baseline-harness`; `ares-blue-v2` vs `ares-blue`. Per contrast also a per-case
   sign test (ties dropped and counted) and a case-level cluster bootstrap 95% CI
   (10,000 resamples, seed 0). Descriptive, no test: `ares-blue-sweep` vs
   `baseline-harness` (REAL-JR's primary under the loose budget), `ares-blue-v2-sweep`
   vs `ares-blue-v2`, and the budget effect on the exposed cases (§2.4).
6. **Views (printed beside the primary, labelled):** "limit-stop-as-failure" (a run
   ended by a limit counts as a failure, the REAL-JR rule) and "excl-limit-stops"
   (runs that ended on a limit are dropped).
7. **Secondary metrics** (§9.2; no test, no claim).
8. **Power** (quoted from the Validator; recomputed there). Indicative: with 12
   cases, 3 repetitions, case-level baseline heterogeneity (sd 1 on the logit
   scale around a 40% baseline), the primary test has about 0.66 power for a common
   odds ratio of 4, about 0.93 for 7.4 and about 0.39 for 2.7. A looser budget
   probably raises the baseline's rate, which changes these numbers; the Validator
   recomputes them for the amendment. A null therefore rules out only large
   effects; repetitions are fixed at 3 and are not extended after any result. Holm
   over three lowers the power of the secondaries only.
9. **Disclosures, verbatim:** the v2 design was informed by the exposed cases; the
   budget regime is new and loosened for every arm equally, so results do not pool
   with REAL-JR's and part of REAL-JR's gap may have been budget; v2 has tools the
   baseline lacks (arm design, not task input); the prompt differs from the
   baseline's by design; v2 and the frozen arms share the loop but not the toolkit;
   the freeze gate (a) used outcomes on seen cases and was a regression guard; wall
   time carries model-API latency noise, mitigated by interleaving and recorded
   separately; one model; private cases reported only as aggregates; a null at this
   power rules out only large effects; implementation and tuning agents did not
   read the held-out cases.
10. **Pins:** the commit, the config hashes of the five arms, the sandbox image,
    the budget and ceilings file hashes, the spend caps, the launcher rule (§11.4),
    the arm rotation.
11. **Stop and exclusion rules** as in REAL-JR A7: stop on a provider 5xx streak,
    an admission refusal or any abort; keep every logged run; never score an
    outage as a fix failure (such a run is excluded and reported); only complete
    strata (3 repetitions in all five arms) are analysed; the analysis runs once.
12. **No change after the first confirmatory result** to any arm, prompt, tool,
    config, budget or the analysis; a later change is a new study.

### 10.4 What "identical task input" means here

One `RemediationTask` (report, workspace copy, protected paths, **budget**,
`output_format`, tools set, exposure) and one `ArmContext` (model, temperature,
sandbox factory) are built per (case, repetition) by the evaluator and handed to
every arm. The budget is the study budget for all five arms. The test compares the
serialised task and context across arms. What differs is the arm: its prompt, its
tools, what it chooses to show the model. That is disclosed in the amendment as an
arm-design difference, which is what is being tested.

### 10.5 Held-out isolation

The fresh cases are held out: they exist so that the confirmatory result is not
shaped by the people and agents who built and tuned v2.

- **Implementation and tuning agents SHALL NOT read the held-out cases' files**:
  not their code, reports, oracles, manifests, reference fixes, variants, run
  records or traces, in any form (read, list, search, import, copy). That includes
  QA and Validator subagents working on this change. If a task seems to need a
  held-out file, it stops and asks a human.
- **What is held out.** The register `labs/blue/heldout_cases.yaml` (path
  prefixes and opaque ids only, no content; the user maintains it; task 0.3 asks
  for it). Until the user confirms it, the default is: everything under
  `labs/xben/` and every case directory not listed in `labs/blue/exposed_cases.yaml`
  and not an earlier-study case already in the repository at the commit of this
  change. Until the register exists, graph fixtures are synthetic or taken from the
  exposed cases.
- **Enforcement.** A test scans the v2 code, fixtures, configs and dev scripts for
  held-out prefixes and ids and fails on a hit; dev invocations refuse a held-out id
  (§10.1 lint). Agent prompts for this change carry the rule at the top.
- **Corollary.** The extractors, the sibling shape and the guard heuristics are
  developed against synthetic fixtures and the exposed cases only; they may
  therefore miss conventions that appear only in the fresh cases, which is part of
  what the confirmatory run measures.

### 10.6 Confirmatory amendment of 2026-11-30 (supersedes 10.3 items 1 to 6 and 8 where they differ)

The user decided, after the freeze (commit 0883011, round-3 pin 505a63d) and with the 13 fresh
cases in hand, the following. The normative text is the spec requirement "Confirmatory design
(amendment of 2026-11-30)"; this section gives the reasons and the arithmetic.

- **Cases.** 13 confirmatory (register commit 993f0db, sha256 cbf2c40d...), plus the 2 XBEN
  saturated-slice cases in a last, labelled "contaminated" block, junior only, never pooled. The
  XBEN cases are public and in the upstream benchmark's training reach; they are a contamination
  probe, not evidence for the claim.
- **Repetitions 2** (was 3; user decision 2026-11-30, a spend decision). The power statement of 10.3
  item 8 is therefore weaker still: with 13 cases and 2 repetitions the exact test has fewer
  informative strata per run; a null rules out only large effects. One-sided because the question
  is directional (does v2-sweep beat the baseline), fixed before any result.
- **Three report tiers** (user decision): junior, mid-level technical, expert (red-agent). The
  primary stays on the junior tier, where the REAL-JR gap was measured and where the arms'
  verification work matters most; the other tiers are secondary and descriptive of how the gap
  changes with report quality. Tiers are blocks, never pooled; the expert tier can make the
  baseline's job easy (the report names the sink and the fix class), which is itself the finding.
- **Order and dropping rule.** Junior, mid, expert, XBEN. Spend can run out; the rule that makes
  the outcome interpretable is that a block is either complete or absent: the primary is the first
  block, so the claim survives any later shortfall, and nothing is analysed from a block that stopped
  midway (it would compare arms on unequal cells). A block starts only if its expected cost fits in
  the remaining admitted spend.
- **Scoring.** Primary `strict_fix` over reported-class probes only (user-approved 2026-11-30,
  dev log "Scoring decision"); found extra bugs separate and descriptive. Scorer of record: the live
  harness result re-scored for every run of every arm by the pinned B1 (warm build) and B2 (faithful
  doubles) scorer, unconditionally, so no arm is re-scored selectively.
- **Secondary family.** 14 one-sided contrasts under Holm (junior 4, mid 5, expert 5). A large
  family costs power on the secondaries only; the primary is a single pre-specified test and is not
  adjusted.
- **Disclosures added to 10.3 item 9:** the freeze gate (a) was passed only after two scorer
  corrections (B1, B2) of the dev data, approved by the user and applied to every arm; the tier-3
  reports are written by a separate agent that has read the held-out cases (they are
  part of the task input, not of Blue's design) and the tier-2 and tier-3 report contents are the
  evaluator's, not the arms'; the XBEN pair is contaminated; the 13 cases come from two application
  families, so the effective number of independent clusters is smaller than 13 (the case-level
  bootstrap does not model the family).

## 11. Cost estimate and spend caps (new regime)

### 11.1 Per-run rates (REAL-JR private-stratum aggregates, pinned price)

REAL-JR measured, per run: `baseline-harness` 0.0094 USD, `ares-blue` 0.0178,
`ares-blue-sweep` 0.0587 (the token-heavy arm), the dearest single run 0.0698. The
new regime lets runs that REAL-JR cut at 40 calls go on, so the planning rates
scale up; the factors are judgement, stated so they can be checked, and the dev
phase replaces them with measured values before the confirmatory cap is fixed.

| Arm | Measured (REAL-JR) | Planning, new regime | Upper bound | Basis |
|---|---|---|---|---|
| `baseline-harness` | 0.0094 | 0.012 | 0.014 | x1.25 / x1.5: it finished most runs already |
| `ares-blue` (frozen) | 0.0178 | 0.027 | 0.036 | x1.5 / x2: cut runs continue |
| `ares-blue-sweep` (frozen) | 0.0587 | 0.088 | 0.120 | x1.5 / x2: 11 of its runs were cut at the ceiling |
| `ares-blue-v2` | n/a | 0.030 | 0.040 | 1.2x the old planning rate: no reserve, more room |
| `ares-blue-v2-sweep` | n/a | 0.050 | 0.075 | 4 ceremony calls not 7; the graph reads and a longer tail |

The per-run USD ceiling is 0.50. Public-stratum runs cost a fraction of the
private rates (REAL-JR public: 0.302 USD for 45 runs, about 0.0067 per run); dev
estimates take 0.25 of the private rate as planning and 0.35 as the upper bound.

**Admission reservation.** Each attempt reserves its worst case (the whole token
ceiling at the dearer pinned price, the existing `worst_run` rule) and is admitted
only while recorded spend plus that reservation stays within the cap. At the 1.7M
token ceiling the reservation is **2.04 USD** per attempt (REAL-JR: 1.20 for 1M), so
a cap C admits attempts only while recorded spend is at most C - 2.04. It is a
margin, not an expected spend.

**The caps come from the user's balance, not from a formula.** The user's DeepSeek
balance is about 16 USD in total (decision after the first draft, which had a 3M
token ceiling, a 3.60 USD reservation and caps of 15.5 and 15.5 USD from the
formula 1.15 x upper bound + reservation). The caps are now **6.00 USD for the
development phase and 9.00 USD for the confirmatory run** (15.00 USD together,
about 1 USD of balance left), each on its own ledger. The first draft's formula
would now give 14.0 and 13.8 USD; the user's balance sets the caps lower, so the
plans below are cut to fit, and where a plan does not fit, that is stated.

### 11.2 Confirmatory run (5 arms x N cases x 3 repetitions)

Per case and repetition the five arms cost 0.207 USD planning and 0.285 USD upper,
so a case (3 repetitions) costs 0.621 planning and 0.855 upper. With the cap at
9.00 USD, spend may reach 6.96 USD (9.00 - 2.04) before the last attempt is
admitted.

| N cases | Runs | Expected | Upper bound | Fits in 6.96 USD at expected? | at upper? |
|---|---|---|---|---|---|
| 8 (descriptive only) | 120 | 4.97 | 6.84 | yes | yes, margin 0.12 USD |
| **12 (minimum for a claim)** | **180** | **7.45** | **10.26** | **no: about 11 complete cases** | **no: about 8 complete cases** |
| 16 | 240 | 9.94 | 13.68 | no: about 11 complete cases | no |

**At these caps the 12-case minimum for a claim is not affordable at the planning
rates**: the cap would have to be at least 9.50 USD (7.45 + 2.04, rounded up to 0.5)
for 12 cases at the expected rate, and 12.5 USD at the upper rate. It becomes
affordable at 9.00 USD only if the measured per-run costs come in at or below about
93% of the planning rates (7.45 x 0.934 = 6.96). The amendment restates the table
after task 7.5 replaces the planning rates by the dev-phase measurements and says
how many complete cases the cap admits at the measured expected and upper rates. If
fewer than 12 complete cases are affordable, the choice (raise the cap, or run fewer
cases as a declared descriptive study, §10.3 item 2) goes to the user BEFORE the
amendment is committed. Because the run order interleaves arms and repetitions per
case (§2.5), a spend stop leaves complete cases, never a lopsided arm. The cap is
the operator's setting (`ARES_MAX_SPEND_USD`), not a design parameter. The
confirmatory run uses a **dedicated spend ledger** (outside the work root, as the
existing guard requires), so earlier spend does not eat the cap.

### 11.3 Dev phase

| Item | Runs | Planning | Upper |
|---|---|---|---|
| Smoke runs (7.1) | a few | 0.30 | 0.50 |
| Reference pass: baseline, `ares-blue`, `ares-blue-sweep` on 4 private and 5 public cases, 3 reps | 81 | 2.00 | 2.93 |
| One round: v2 and v2-sweep on the same cases, 3 reps | 54 | 1.26 | 1.98 |
| **Smoke + reference + one round** | **about 140** | **3.56** | **5.41** |
| Ablation: guard off, graph off; v2 arm, 4 private cases, 3 reps (each variant: 12 runs) | 24 | 0.72 (0.36 each) | 0.96 (0.48 each) |
| Each further round (2 and 3) | 54 | 1.26 | 1.98 |

**Dev cap: 6.00 USD**, on its own ledger, so spend may reach 3.96 USD (6.00 - 2.04)
before the last attempt is admitted. At planning rates the smoke runs, the
reference pass and ONE round fit (3.56 USD, margin 0.40 USD); **neither a second
round nor the full ablation fits beside them** (4.82 and 4.28 USD), and only one of
the two ablation variants (0.36 USD) fits in the margin. At the upper rates not
even one round fits (5.41 USD). Rounds 2 and 3 are therefore NOT planned within this
cap. If round 1 does not hold the gate, the choice between a round 2 (1.26 USD) and
the ablation (0.72 USD, which then also needs a higher cap) goes to the user
together with the logged results (§10.2: tuning stops at the dev cap and the gate
decision goes to the user); there is no top-up from the confirmatory budget.
Together the two caps are 15.00 USD; the expected spend is about 11 USD.

### 11.4 Launcher rules

A guarded launcher outside the repository (as for REAL-JR) refuses to start if the
worktree is not clean and at the pinned commit, if the amendment is not an
ancestor of that commit, if the budget or ceilings file hash differs from the
amendment's, or if `ARES_MAX_SPEND_USD` is below the amendment's cap. Only
`ARES_MAX_SPEND_USD` is read from the env file; the key is never printed.

### 10.7 Staged execution (amendment of 2026-12-01)

User decisions of 2026-12-01: run one repetition now and add the second later, shorten the wall time and
parallelise as far as is safe, tier 2 is the existing "decent" reports. Normative text: spec requirement "Staged
confirmatory execution (amendment of 2026-12-01)" and `V2_PRECOMMIT.md` section 11.

Reasons. (1) Optional stopping: looking at a first repetition and then deciding whether to add the second would be a
data-dependent stopping rule. The design removes the choice: stage 2 is pre-committed, the tests exist only on complete
data, and the analysis tool refuses a one-repetition input unless it is labelled interim, in which case it computes no
test. (2) The authorised set is 6 container-family cases, so the compose family, the 2 XBEN cases and the expert block
are later stages under the identical protocol (a deferred case is not dropped). (3) Concurrency: the harness' resume
and shard layout fix the plan. Cell K goes to shard K mod J, the rotation is keyed on the invocation's global cell
index, and a resume needs the same J; with J = 2 and two repetitions the repetition-2 cells all have odd indices, so
stage 2 effectively runs on one job. The user's rule (at most 3 jobs, and 3 only if at most one authorised case is
.NET) gives J = 2 because all 6 authorised cases share the .NET toolchain image. (4) Spend: 0.1907 USD per cell,
6 cells per block and stage: 1.14 USD; junior and mid, both stages: 4.58 USD against the headroom 10.5 - 2 x 2.04 =
6.42 USD at J = 2 (upper bound at 1.5 times the rate 6.87; the admission rule stops a run that would not fit).

Second amendment of 2026-12-01 (user and maintainer decision, taken before any stage-1 outcome was read, only counts
and infra status having been seen): repetitions = 1 is the complete design and stage 2 is cancelled. The optional-stopping concern of (1) does not arise
because the decision is taken before any outcome is read and no second repetition is added after any result. The
analysis stays as pre-registered, computed once on the one repetition; the study stays descriptive below 12 scorable
cases, so no claim follows from the 6 authorised cases whatever the p-value. Normative text: `V2_PRECOMMIT.md` 11.6 and the
amended requirement "Staged confirmatory execution".

### 11.5 Cost and time of the confirmatory run (amendment of 2026-11-30)

Per-run rates for the 13 private cases are the private-stratum means of the dev data (the
confirmatory cases are application cases like the dev private cases, not the cheap public labs):
`baseline-harness` 0.0099 and the frozen `ares-blue` 0.0195 and `ares-blue-sweep` 0.0785 (round 1);
`ares-blue-v2` 0.0218 and `ares-blue-v2-sweep` 0.0610 (round 3, after the freeze). The all-case means
(round 1 for baseline and frozen arms, round 3 for v2 arms: 0.0063, 0.0115, 0.0412, 0.0121, 0.0347) are the
lower bound. A cell (one case, one repetition, all five arms) costs 0.1907 expected (0.1058 lower,
0.286 upper at x1.5). A block has 26 cells (13 cases x 2 repetitions) and 130 runs.

| Block | Runs | Expected | Lower | Upper (x1.5) | Cumulative expected |
|---|---|---|---|---|---|
| 1 junior | 130 | 4.96 | 2.75 | 7.44 | 4.96 |
| 2 mid | 130 | 4.96 | 2.75 | 7.44 | 9.92 |
| 3 expert | 130 | 4.96 | 2.75 | 7.44 | 14.87 |
| 4 XBEN (public stratum rates) | 20 | 0.15 | 0.15 | 0.45 | 15.03 |
| Total | 410 | 15.03 | 8.4 | 22.8 | |

**Cap (corrected 2026-11-30, review catch).** The 19 USD in the env file counted the 8.49 USD already
settled on the dev ledger; the user's real balance is about 11 USD. The confirmatory run's own cap is
therefore **at most 10.5 USD across ALL blocks and shards**, on ONE shared confirmatory ledger (every
block and every shard reads and writes the same file), passed to every invocation as `--max-spend-usd`.
The launcher refuses a larger cap unless an explicit override variable is set.

Admitted spend is `cap - 2.04 x J - recorded`, with J concurrent attempts (every attempt reserves its worst
case, 2.04 USD at the 1.7M-token ceiling). Compose cases run at J=1 (parallel shards do not support them),
the container-case family at J=2 (the safe figure): admitted 8.46 USD (J=1) and 6.42 USD (J=2) at an empty
ledger. A tier block is the compose family (expected 2.67 USD, 7 of 13 cases) then the container family
(expected 2.29 USD, 6 of 13).
- **Block 1 (junior, the primary) fits at the expected rate**: 4.96 against 6.42 at J=2 (margin 1.46). At
  1.5 times the expected rate (7.44) it does not fit at J=2 (its container family would stop at the cap and
  the primary block would be dropped whole); it does at J=1 (8.46). Running the container family at J=1
  protects the primary at the price of wall time.
- **Block 2 (mid) does not start at the expected rate**: after block 1 the remaining admitted spend is 1.46
  (J=2) or 3.50 (J=1), against 4.96 needed. It would start only if block 1 cost at most 1.46 (J=2) or 3.50
  (J=1) USD, i.e. at about the lower bound (2.75), and only at J=1.
- **Blocks 3 (expert) and 4 (XBEN) do not fit.**
So under the 10.5 USD cap the run will most likely complete **block 1 only**; the mid, expert and XBEN
blocks are dropped whole by the rule. Running all four blocks needs a cap of about 17.1 USD (15.03
expected plus the 2.04 reservation) and a balance that covers it; that is the user's decision, not made
here. The launcher states J and the headroom; this is a planning figure, not a design parameter.

Time. Model plus tool wall per run, private-stratum means: 82 s, 128 s, 220 s (baseline, `ares-blue`,
`ares-blue-sweep`, round 1), 275 s and 320 s (`ares-blue-v2`, `ares-blue-v2-sweep`, round 3): 1,025 s, about
17 minutes, per cell, serial. Scoring and environment (oracle containers, .NET warm build, the compose
cases' service start and 90 s health window, the offline B1/B2 re-score) add an assumed 2 to 4 minutes
per run (measured 3.75 minutes per .NET run in the B1 re-score; not measured for the compose cases),
10 to 20 minutes per cell. So 27 to 37 minutes per cell, 12 to 16 hours per block serial, 36 to 48 hours
for the three blocks, about 2 to 3 hours for the XBEN block. With J=4 jobs the wall time falls to about
a quarter if the host holds four compose stacks at once (not measured; contention can lift model-side
latency and push runs toward the 1,800 s limit, which is listed per arm).

## 12. Risks and mitigations

| Risk | Mitigation |
|---|---|
| The loose budget closes the REAL-JR gap by itself and v2 is credited for it | The frozen ARES arms re-run under the same budget; the design effect is `v2-sweep` vs `ares-blue-sweep`, same regime; the budget effect is reported separately. |
| Held-diff scoring favours an arm that never submits | The same rule for all five arms; the labelled limit-stop-as-failure view; the share of limit stops reported per arm. |
| Wall-clock noise from the model API decides outcomes | Time limit six times the longest observed run; arms interleaved with a rotating order; `model_s` recorded separately; time-limit hits capped in dev and reported. |
| A runaway loop burns money under a loose budget | Call, token and USD ceilings, the admission reservation, the dedicated ledger and caps. |
| Tuning on exposed cases overfits | At most 3 rounds, every run logged, only listed knobs and defect fixes, a gate set beforehand, a fresh and disjoint confirmatory set (lint), no change after the first result. |
| The graph over-matches by name, misses a convention, or misleads | Every row carries a confidence; extractor coverage is in every header; absence of a guard edge is worded as "none found"; `resolved_elsewhere` requires a graph relation AND a changed hunk; regex fallback is labelled `lexical`. |
| The graph leaks case knowledge | Workspace-only input through the tool layer, import test, determinism and "oracle file outside workspace" tests, no-leak review by the Validator; config values never stored. |
| Parsing untrusted source with native parsers | Parsing is not execution; per-file exceptions and the 20 s cap degrade to regex or partial, never abort; caps on files, size, nodes and edges. |
| The guard blocks a legitimate re-run | The first repeat always runs, an identical OUTPUT is required, a call that may write a file ends the memory of the others, timeouts exempt, internal errors fail open, hits counted and reviewed in dev. |
| Implementation agents see held-out cases | The register, the scan test, the rule at the top of every agent prompt (§10.5). |
| Prompt asks to distrust a report that is right | Report type recorded per case; effect read by type if more than one. |
| Another session's uncommitted edits reach the run | Scored runs execute from a clean pinned worktree (REAL-JR practice). |
| Too few fresh cases | Minimum N = 12 for a claim; below that the study is declared descriptive; the run waits. |
| The spend caps (6.00 dev, 9.00 confirmatory, user balance) do not cover the plan | Stated in §11: at planning rates one dev round fits and 12 confirmatory cases do not (about 11 complete). The amendment restates the table from measured costs; if 12 cases are unaffordable the choice (raise the cap or declare the study descriptive) goes to the user before the amendment is committed; interleaving keeps every stop complete. |

## 13. Open questions

1. The study budget: 1800 s binding; 300 calls, 1,700,000 tokens and 0.50 USD as
   ceilings. Confirm or adjust (the values are justified in §2.2 from the 301 s
   maximum).
2. The USD ceiling route (§2.6): an evaluator-side cost watch, with the token
   ceiling as the documented fallback if the baseline cannot be metered
   identically. Confirm.
3. The family rule was first specified from inferred (duration-based) evidence. Task
   0.2 and the QA live runs showed the environment failures are not all instant
   (NuGet, 6 to 12 s) and that fast model errors are common, so the rule is keyed on
   an error signature (§4.3) and there is no duration knob.
4. tree-sitter: the exact grammar pins, and where "PHP where cheap" stops (full
   tree-sitter extractor versus regex only). Decided in task 3.7 after the other
   extractors exist.
5. Ownership-guard detection is heuristic (§5.2). What minimum recall on the
   synthetic fixtures must each extractor meet before dev starts? Proposed: every
   fixture's expected edge set is found, and `unguarded_routes` returns the planted
   route and no other on each fixture.
6. How many of the fresh cases carry accurate (not junior) reports? If none, the
   v2 prompt's "distrust the report" framing is untested on accurate reports.
7. Gate (a) reading: "no regression on any case by more than 1/3" is implemented as
   a drop of at least 2 of 3 repetitions on a case. Confirm the reading.
8. If the gate has not held after round 3 or at the dev cap: stop and ask the user
   (proposed, §10.2), or freeze and disclose. Confirm.
9. The primary success definition changes from REAL-JR's (held diff counts, §7) and
   the REAL-JR rule becomes a labelled view. Confirm.
10. Arm order within a cell: a fixed rotation (proposed) or a seeded shuffle.
