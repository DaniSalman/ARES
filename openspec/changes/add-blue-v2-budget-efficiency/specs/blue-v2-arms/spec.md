# Blue v2 arms (budget efficiency)

## ADDED Requirements

### Requirement: Frozen arms are unchanged

The system SHALL add two arms, `ares-blue-v2` and `ares-blue-v2-sweep`, as new
modules. The arms `ares-blue` (the frozen champion), `ares-blue-single`,
`ares-blue-phased`, `ares-blue-sweep` and `baseline-harness` SHALL stay
byte-identical in behaviour: their system prompts, tool schemas, tool results,
default budgets and configuration SHALL NOT change. A pin file
(`configs/blue/v2/frozen-pins.json`) SHALL be recorded before any v2 code lands
and SHALL hold, per frozen ARES arm, the sha256 of its system prompt for each
comment policy, the sha256 of its canonical tool-schema JSON and the transcript
digest of a scripted fake-LLM run; and, for `baseline-harness`, the sha256 of its
module, the pinned mini-swe-agent version and the sha256 of its rendered task
template. The test suite SHALL fail when any pin differs. The shared loop
(`src/ares/blue/loop.py`) SHALL NOT change in a way that alters any pinned
behaviour; any new hook SHALL be additive and default-off.

#### Scenario: A shared edit leaks into a frozen arm

- **WHEN** a change to a shared module alters the system prompt, a tool schema or
  the scripted transcript of a frozen arm
- **THEN** the pin test fails and names the arm and the pinned quantity

#### Scenario: Baseline is untouched

- **WHEN** the pin test runs on the branch that adds the v2 arms
- **THEN** the `baseline-harness` module hash, the mini-swe-agent version and the
  rendered task template hash equal the recorded pins

#### Scenario: v2 arms are not champion candidates

- **WHEN** the champion-selection tool lists the arms it screens
- **THEN** neither v2 arm is in its arm order, and
  `configs/blue/ares-blue.yaml` and `configs/blue/champion-justification.json`
  are unchanged

### Requirement: v2 arm composition and configuration

`ares-blue-v2` SHALL be one ReAct conversation over the frozen toolkit with the
guarded tools, `read_many`, `graph_query` and the budget mechanisms of this
specification. `ares-blue-v2-sweep` SHALL be one phased conversation with the
slim sweep workflow of this specification. Both SHALL be built from the same
`ArmDeps` as every other arm, SHALL return the same `RemediationResult`, and SHALL
use the same trace export. Each SHALL be registered under its name and SHALL be
selectable by `ares eval blue --arms`. Their configuration (`configs/blue/v2/`)
SHALL expose switches for `guard`, `graph`, `repo_map` and `budget_line`, and the
values `reserve_calls`, `reserve_tokens_k`, `read_many_max_items` and
`sweep_query_cap`. The configuration SHALL reject a model name or a sampling
temperature, as `BlueConfig` does. v2 code SHALL wrap or compose the frozen tools
and SHALL NOT reimplement `shell`, `run_tests`, `edit`, `write`, `read` or `search`.

#### Scenario: Arm is registered and runs

- **WHEN** `ares-blue-v2` is requested by name with a scripted LLM on a fixture
  case
- **THEN** the run returns a `RemediationResult` whose diff comes from the
  workspace and whose trace is exported like any ARES arm's

#### Scenario: Config rejects a model

- **WHEN** a v2 configuration sets `model` or `temperature`
- **THEN** loading fails with an error naming the field

#### Scenario: Switches turn a mechanism off

- **WHEN** the configuration sets `guard: false`
- **THEN** `shell`, `run_tests`, `edit` and `write` behave exactly as the frozen
  tools in that run

### Requirement: Fail-fast guard

The v2 arms SHALL answer a repeated, identical, failing `shell` or `run_tests`
call with a short harness-authored observation instead of executing it. A call is
a repeat when its signature (tool and normalised command, with the selector for
`run_tests`) was already executed in the current epoch and failed with a nonzero
exit code. A timeout SHALL NOT count as a failure for this rule. The epoch SHALL
advance after any successful `edit` or `write` and after any `shell` command that
is not provably read-only; read-only calls SHALL NOT advance it. The observation
SHALL name the earlier call, SHALL carry at most one quoted output line of it
inside the untrusted-data envelope, and SHALL tell the model to change something
or stop verifying. A guard answer SHALL be charged as one tool call. The guard
SHALL NOT execute, rewrite or reorder a command, SHALL NOT read oracle, `retest`
or case information, and on an internal error SHALL let the call run and record
the error in the diagnostics note.

For the build-tool families in the guard's fixed list, after
`family_threshold` failures that each returned in under `fast_fail_s` with the
same output prefix, the guard SHALL answer every later call of that family
(whatever its arguments, whatever the epoch) with a message that the toolchain
does not run in this sandbox. A `run_tests` refusal for an unsupported
repository SHALL be reported in full once, and a second such refusal SHALL be
answered with the short observation.

#### Scenario: Identical failing build is not re-run

- **WHEN** a build command exits nonzero at call 17, no edit happens, and the
  model sends the same command again
- **THEN** the sandbox is not invoked, the observation says "Same failure as call
  17", and one tool call is charged

#### Scenario: An edit resets the repeat memory

- **WHEN** the same failing command is sent again after a successful `edit`
- **THEN** it runs

#### Scenario: A read-only shell command does not reset the epoch

- **WHEN** a failing build command is followed by `ls` and the same build command
- **THEN** the second build command is answered by the guard

#### Scenario: A timeout is not a failure

- **WHEN** a command times out and is sent again unchanged
- **THEN** it runs

#### Scenario: A fast-failing toolchain is closed after two failures

- **WHEN** two calls of one build-tool family return nonzero in under
  `fast_fail_s` with the same output prefix, an edit follows, and a third call of
  the family with different arguments is sent
- **THEN** the guard answers it with the "does not run in this sandbox" message
  and the sandbox is not invoked

#### Scenario: Guard error fails open

- **WHEN** the guard raises internally while handling a call
- **THEN** the call runs through the frozen tool and the diagnostics note counts
  one guard internal error

### Requirement: No-op edits are rejected

The v2 arms SHALL refuse an `edit` or `write` that would leave the target file
byte-identical (including `old` equal to `new`), before the frozen tool is
invoked. The refusal SHALL name the files the held diff already touches. It SHALL
be charged as a tool call, SHALL NOT count as a protected-write attempt or a key
refusal, and SHALL NOT advance the guard's epoch. All other `edit` and `write`
behaviour, including protected-path refusal and key-level exemptions, SHALL be the
frozen tool's.

#### Scenario: Identical replacement

- **WHEN** the model sends `edit` with `old` equal to `new`
- **THEN** the call is refused as a no-op, the file is unchanged, and neither
  `edit_refusals` nor `key_refusals` changes

#### Scenario: Protected path stays protected

- **WHEN** the model sends a real `edit` to a locked protected path
- **THEN** the frozen refusal is returned and `edit_refusals` is incremented, as
  for every arm

### Requirement: Multi-file read

The v2 arms SHALL offer `read_many`, taking 1 to `read_many_max_items` (default 8)
items `{path, start?, end?, view?}` in one tool call. Each item SHALL be resolved
with `ToolContext.resolve` and SHALL follow the frozen `read` semantics for its
`view`, the comment policy (envelope, comment markers, the `stripped-first`
default view and the recording of raw reads) and line numbering. The result SHALL
respect the shared result cap by splitting it over the items and SHALL mark each
item that was cut with the line to continue from. A bad item (a missing path, a
directory, or a path outside the workspace) SHALL produce an inline error for that
item only; the call SHALL fail only if every item fails. A protected file remains
readable, as for `read`. It SHALL charge one tool call.

#### Scenario: Two files and a range in one call

- **WHEN** `read_many` is called with the sink file range 1-80, a second file, and
  a third file range 10-20
- **THEN** one result carries the three numbered excerpts and exactly one tool
  call is charged

#### Scenario: Path escape is refused per item

- **WHEN** one item names `../outside.txt` and another a workspace file
- **THEN** the first item shows the workspace-confinement refusal, the second is
  read, and the call succeeds

#### Scenario: Raw reads are still recorded

- **WHEN** the comment policy is `stripped-first` and an item asks for `view: raw`
- **THEN** the raw read is recorded with its path and step in the tool counters

#### Scenario: Cap is shared

- **WHEN** eight items together exceed the result cap
- **THEN** the result stays within the cap and every cut item names the line from
  which to continue

### Requirement: Workspace-only code graph

The v2 arms SHALL build, at run start and before the first model call, an index of
definitions, call and reference sites and route declarations from the files under
the run workspace that the frozen `search` tool could search, and from nothing
else. The index builder SHALL accept only the workspace path; it SHALL NOT read,
import or be given any case manifest field, ground truth, route map, oracle,
reference fix, PoC, variant, canary, pristine copy or run record. The index SHALL
be a pure function of the workspace file contents: equal trees SHALL give equal
`index_digest` values. Building SHALL NOT charge a tool call; its wall time SHALL
be charged to the run meter. A build that exceeds its caps SHALL produce a partial
index whose every result is marked `index: partial`; an internal build error SHALL
disable the graph tools and SHALL be recorded in the diagnostics note as
`graph: unavailable(<reason>)`. A language with no extractor SHALL be reported as
not indexed and SHALL never be guessed. Before each query the index SHALL
re-extract the files whose content changed since the last build.

#### Scenario: No oracle input

- **WHEN** the index module's imports are inspected
- **THEN** it imports none of the case, oracle, retest or route-map modules, and
  its builder has no parameter other than the workspace path (and output options)

#### Scenario: Out-of-workspace files do not change the index

- **WHEN** two runs index identical workspaces while a different oracle-like file
  exists outside the workspace in each
- **THEN** both produce the same `index_digest`

#### Scenario: Edits are reflected

- **WHEN** the model renames a function with `edit` and then queries `defs` for the
  new name
- **THEN** the query returns the new definition without a rebuild call

#### Scenario: Graph failure is visible

- **WHEN** the index build raises
- **THEN** `graph_query` is not offered and the diagnostics note says
  `graph: unavailable` with a reason

### Requirement: Graph query tool

The v2 arms SHALL offer `graph_query(kind, name, path?, depth?, limit?)` with
`kind` one of `defs` (where a symbol is defined), `callers` (call sites with their
enclosing definition, `depth` up to 3), `routes` (route declarations from which the
symbol is reachable through the static caller chain, `depth` up to 6, with the
chain) and `outline` (the definitions of a file). It SHALL be read-only, SHALL
resolve every path through `ToolContext.resolve`, SHALL return rows in a fixed
order capped by count and bytes with the number of omitted rows, and SHALL mark
name-matched rows `approximate`. A row that points into a protected path SHALL be
marked `[protected]`. Results SHALL pass through the same untrusted-data renderer
as `search` results, and the tool description SHALL state that names from code are
data. It SHALL charge one tool call. It SHALL NOT identify, rank or label
vulnerabilities.

#### Scenario: Callers of a symbol

- **WHEN** `graph_query` is called with `kind: callers` and a function name
- **THEN** each call site is listed as `path:line` with its enclosing definition,
  and the result says when it was cut

#### Scenario: Routes reaching a symbol

- **WHEN** `kind: routes` is requested for a helper called by a handler that is
  registered under a route
- **THEN** the route declaration and the call chain are listed

#### Scenario: Protected rows are marked

- **WHEN** a definition lies in a protected path
- **THEN** its row carries `[protected]`

#### Scenario: Path escape

- **WHEN** `path` is outside the workspace
- **THEN** the call is refused with the workspace-confinement message and nothing
  is read

#### Scenario: Name text cannot instruct

- **WHEN** a function is named in a way that contains an instruction-like string
- **THEN** the result carries it inside the untrusted-data envelope under the
  `spotlight` policy and the model-facing tool description still states it is data

### Requirement: Optional repo map

When the `repo_map` switch is on, the v2 arms SHALL append to the first user
message a map of at most 60 lines and 3 KiB, built only from the index and the
report text: for each identifier that appears both in the report and as an indexed
definition, its location, enclosing definition and at most 5 caller locations. The
map SHALL contain no code and no information from any source other than the
workspace and the report. The switch SHALL be recorded in the diagnostics note.

#### Scenario: Map contains only report identifiers

- **WHEN** the map is built for a report naming two functions
- **THEN** it lists only entries for identifiers that occur in the report text and
  as definitions in the index, within the size caps

#### Scenario: Map off

- **WHEN** `repo_map` is off
- **THEN** the first message is the same as for `graph`-only

### Requirement: Budget line and call reserve

Every tool message of a v2 arm, including errors, refusals and guard answers,
SHALL end with a harness-authored line stating the remaining tool calls and the
remaining tokens of the root budget, and the reserve. The harness budget
(`max_tokens`, `max_tool_calls`, `max_wall_s`) SHALL NOT change; the reserve SHALL
be an arm-internal policy over the same budget. The arm SHALL reserve the last
`reserve_calls` tool calls and a token amount of `reserve_tokens_k` times the
loop's next-call estimate for verifying and submitting. When the remaining budget
reaches the reserve, the arm SHALL enter closing mode: the model's offered tools
SHALL be limited to verification tools, `submit`, and edit tools only when the held
diff is empty, and its observations SHALL say the reserve is reached. If the
closing segment ends without a successful `submit`, the harness SHALL submit the
held workspace diff using one root tool call held back for that purpose, with an
empty `final_report`, a `finding_verdict` of `fixed` for a non-empty diff and
`unable_to_fix` for an empty one, and a note `reserve_submit: harness` in the
diagnostics. The harness SHALL NOT select, revert or repair a diff, and SHALL NOT
consult `retest`, an oracle or case information. If the root budget ends before
closing mode can start, the run SHALL end as a budget stop as in the frozen arms.

#### Scenario: Budget line on every message

- **WHEN** any tool call, including one that errors, returns
- **THEN** its message ends with `[ARES budget] calls left: ...` using the root
  meter's values

#### Scenario: Reserve reached with a held diff

- **WHEN** the remaining calls reach the reserve while the workspace holds a diff
- **THEN** the arm offers only verification tools and `submit`, and the
  observations say the reserve is reached

#### Scenario: Harness submits when the model does not

- **WHEN** closing mode ends without a successful `submit` and the workspace holds a
  diff
- **THEN** the harness submits that diff, `budget_exhausted` is false,
  `final_report` is empty and the diagnostics note records
  `submitted_by: harness`

#### Scenario: Empty diff at the reserve

- **WHEN** the reserve is reached and the held diff is empty
- **THEN** the arm still offers `edit` and `write` and no search or sweep tools

#### Scenario: Harness budget is unchanged

- **WHEN** a v2 run and a frozen-arm run are given the same task
- **THEN** both receive the same `Budget` values and the root meter caps are those
  values

### Requirement: Slim sweep

`ares-blue-v2-sweep` SHALL use these phases: Analyze (one exit,
`finish_analysis`, carrying the sink hypotheses, the invariant and the pattern),
Sweep, Patch, and Verify and Report (exit: `submit`). `sweep_query` SHALL be
capped at `sweep_query_cap` (default 4) calls per run; a further call SHALL be
refused with the count. The graph tools SHALL be offered in Analyze, Sweep and
Patch, and a hit shown by `graph_query` SHALL be a valid triage target. `finish_sweep`
SHALL be tolerant: an omitted shown hit SHALL be recorded as `unsure` with
`auto: true` and the observation SHALL state how many were auto-triaged; an empty
triage SHALL be accepted when at least one query ran; an entry that was never shown
or a malformed entry SHALL be refused with a message naming every invalid field and
entry. Every phase-exit refusal SHALL name all of its missing or invalid items in
one message. Closing mode (budget reserve) SHALL override the gates.

#### Scenario: Merged first exit

- **WHEN** the model calls `finish_analysis` with a hypothesis, an invariant and a
  pattern
- **THEN** the phase advances to Sweep with one call

#### Scenario: Query cap

- **WHEN** a fifth `sweep_query` is sent
- **THEN** it is refused with "4 of 4 sweep queries used" and is charged as a call

#### Scenario: Partial triage is accepted

- **WHEN** `finish_sweep` triages 3 of 5 shown hits
- **THEN** the phase ends, the 2 omitted hits are recorded `unsure` with
  `auto: true`, and the observation says 2 were auto-triaged

#### Scenario: Invented hit is refused

- **WHEN** `finish_sweep` includes a `file:line` no query or graph result showed
- **THEN** it is refused and the message names that entry

#### Scenario: Gate message is complete

- **WHEN** `finish_patch` is refused for two unpatched same-bug hits and a
  malformed resolution
- **THEN** one message lists both hits and the malformed field

### Requirement: Verified `resolved_elsewhere`

In `ares-blue-v2-sweep`, a `resolved_elsewhere` entry SHALL be accepted only if its
`by` is a `file:line` that lies inside a changed hunk of the current workspace diff
in an existing file AND is related to the hit in the index: the definition
enclosing the hit is the definition enclosing `by`, or calls it directly or through
at most 3 caller steps, or both call a callee defined at `by`. If the hit's
language is not indexed or the index is partial, the entry SHALL be refused. A
refusal SHALL say which condition failed and SHALL name the honest alternatives
(patch the hit, or triage it `safe` or `unsure` with evidence). A free-text
justification alone SHALL never discharge a same-bug hit.

#### Scenario: Cited line is not in a changed hunk

- **WHEN** `by` points at an unchanged line
- **THEN** the entry is refused and the message says the line is not in a changed
  hunk

#### Scenario: Cited change is unrelated

- **WHEN** `by` is in a changed hunk of a function that neither contains, calls nor
  shares a callee with the hit
- **THEN** the entry is refused and the message says no index relation was found

#### Scenario: Shared helper fix

- **WHEN** the hit calls a helper and `by` is a changed line inside that helper
- **THEN** the entry is accepted

#### Scenario: Unindexed language

- **WHEN** the hit is in a file whose language has no extractor
- **THEN** the entry is refused with the alternatives

### Requirement: v2 role prompt

The v2 arms SHALL use a role text that does not contain the instruction to patch
"with the smallest correct change", that states that the report is an analyst's
hypothesis whose locus, scope claims and suggested fix are to be verified against
the code, that asks for the same flaw to be fixed wherever it occurs without
changing behaviour a legitimate caller relies on, and that explains the budget line
and the reserve. The v2 system prompt SHALL keep, in their existing order, the RoE
authorization block with the allowlist line, the untrusted-data rule, the comment
policy text and the shared output format. The frozen `ROLE` text SHALL NOT be
edited.

#### Scenario: Smallest-change wording is absent

- **WHEN** the v2 system prompt is built
- **THEN** it does not contain "smallest correct change" and does contain the
  authorization block and the untrusted-data rule before the role

#### Scenario: Frozen role is intact

- **WHEN** the pin test reads the frozen arms' prompts
- **THEN** they still contain the original role text

### Requirement: Diagnostics without schema change

The v2 arms SHALL record their mechanism diagnostics (guard hits by kind, no-op
edits rejected, `read_many` use, graph status, digest and query counts, whether the
repo map was on, closing-mode entry call and who submitted, phase-exit rejections,
sweep queries, auto-triaged hits and `resolved_elsewhere` outcomes) as one JSON
note in `harness_notes`, and as `ares.v2.*` span attributes. `RemediationResult`,
the run record and the funnel SHALL NOT gain or lose fields because of this
change. The diagnostics SHALL never be read by any oracle or funnel stage.

#### Scenario: Note present

- **WHEN** a v2 run finishes
- **THEN** `harness_notes` contains one `[ARES v2 diagnostics]` JSON block with
  the fields above

#### Scenario: Schema unchanged

- **WHEN** the run record schema is compared with its pre-change snapshot
- **THEN** the two are equal

### Requirement: Per-tool test modules

Each new or wrapped tool SHALL ship its own test module that covers the happy path
and the guard and refusal paths: the guard (repeat, epoch, timeout, family rule,
unsupported `run_tests`, fail-open), the no-op edit rejection, `read_many`, the
index builder and its no-leak properties, `graph_query`, the repo map, the budget
line and reserve, and each slim-sweep exit and the `resolved_elsewhere`
verification. No tool SHALL be merged without its module, and tests SHALL use the
scripted `FakeLLM` and fake sandbox, never a real model or real network.

#### Scenario: Every tool has a module

- **WHEN** the test inventory is checked against the list of v2 tools
- **THEN** each tool has a test module with at least one happy-path test and one
  refusal-path test

#### Scenario: Tests need no network

- **WHEN** the v2 tests run with sockets disabled
- **THEN** they pass
