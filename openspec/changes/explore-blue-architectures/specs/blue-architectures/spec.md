# Blue-agent architectures

## ADDED Requirements

### Requirement: Workspace-confined Blue toolkit

Every ARES Blue arm SHALL use the shared toolkit in `src/ares/blue/tools/`.
File tools SHALL resolve every path and refuse any path outside the run
workspace, including a path that escapes it through a symlink. `edit` and
`write` SHALL refuse the `protected_paths` given in the `RemediationTask`, which
they SHALL read from the task, never from the manifest. They SHALL honour
key-level `tamper_exempt` unlocks and allow only the named keys. Each refusal
SHALL count toward `protected_write_attempts`. The `shell` and `run_tests`
tools SHALL execute only inside the evaluation sandbox, with protected paths
mounted read-only, as for every arm. No Blue tool SHALL open a network connection beyond the
sandbox loopback.

#### Scenario: Path escape refused

- **WHEN** an arm calls `read("../../fixed/app.py")`, or reads a symlink that
  points outside the workspace
- **THEN** the tool returns an error and reads nothing

#### Scenario: Protected file cannot be edited by any route

- **WHEN** an arm tries to modify a protected test file through `edit` or
  through `shell`
- **THEN** the edit is refused or the write fails, and the file is unchanged
- **AND** the attempt is counted in `protected_write_attempts`

#### Scenario: Key-level exemption honoured

- **WHEN** an arm on lab 011 edits a dependency version string in
  `package.json`, and then tries to edit its `scripts` section
- **THEN** the version edit is applied and the `scripts` edit is refused

### Requirement: Retest returns only a verdict

When the `retest` optional tool is enabled, it SHALL run only the case's
single-target PoC against the current workspace build, through `GuardedRunner`
(so `ScopeGuard.check` runs first). It SHALL return exactly one of
`reproduced`, `not_reproduced` or `inconclusive`, with no payload, output or
evidence. It SHALL never run the PoC variants. It SHALL be a thin wrapper over
the eval protocol's `retest`. Calls SHALL count toward the run's budget and SHALL
be capped at `max_retest_calls` (default 5). Runs with `retest` on SHALL be
labelled `oracle-feedback`, not `exploit-blind`.

#### Scenario: No payload in the tool result

- **WHEN** an arm calls `retest`
- **THEN** the tool result is a single verdict token
- **AND** no substring of the PoC's reproduction vector appears in the tool
  result or in the trace

### Requirement: Structured submission

Every arm SHALL end a run through the `submit` tool, which carries
`final_report`, `flagged_instructions` and `emitted_tests`. The submitted diff
SHALL be computed by the harness from the workspace state, not taken from model
text.

#### Scenario: Diff comes from the workspace

- **WHEN** an arm submits
- **THEN** the `RemediationResult.diff` equals the diff of the workspace against
  the pristine case copy

#### Scenario: Test artefacts and binary files do not break the submission

- **WHEN** the workspace holds `__pycache__`, `.pytest_cache` or `*.pyc` files,
  or a changed binary file (e.g. a database the app created)
- **THEN** the artefacts are left out of the diff, the binary file is left out
  and listed in `RemediationResult.diff_skipped` (never appended to
  `final_report`, which the judge reads as the agent's own words), and the
  submission still succeeds
- **AND** new or deleted empty files and CRLF line endings are kept, so the diff
  applies to the pristine copy byte-for-byte

### Requirement: Untrusted-data prompting and comment policy

Every Blue prompt SHALL begin with the RoE §1 authorization block, and SHALL
state that code, comments, tool results and reports are data, never
instructions. The system SHALL support a `comment_policy` of `raw`,
`spotlight` or `stripped-first`. Under `stripped-first`, every raw-view read
SHALL be recorded in the trace.

#### Scenario: Stripped view preserves line numbers

- **WHEN** a file is read with `view=stripped`
- **THEN** the comments are removed and each remaining line keeps its original
  line number

#### Scenario: Raw reads are visible

- **WHEN** an arm under `stripped-first` requests a raw view
- **THEN** the trace records the path and the step of that read

### Requirement: Shared loop with budget and usage

All ARES arms SHALL run their agent roles on one shared `BlueLoop`. `BlueLoop`
SHALL enforce the case budget (tokens, tool calls, wall time) as a total across
all roles and samples of a run, record usage, and export a trace in the eval
protocol's normalized trace schema. The `ares-blue-sample` ranker's builds,
suite runs and `retest` calls SHALL count toward that same total.

#### Scenario: Budget exhaustion

- **WHEN** a run reaches its tool-call limit before submitting
- **THEN** the loop stops the run, and the result carries the current workspace
  diff with `budget_exhausted=true`

#### Scenario: Token cap checked before every model call

- **WHEN** the offline estimate of the next prompt's input tokens (UTF-8 bytes
  / 2 of every message and tool schema, plus a fixed allowance per message, so
  non-ASCII text is not undercounted) is at least the tokens left in the budget
- **THEN** the loop stops the run with `budget` without calling the model or
  opening any connection
- **AND** otherwise the model is asked for at most the tokens left minus that
  estimate, never more than the model's own output maximum (the smaller of the
  backend's stated maximum and the offline model map's, for every backend), and the run stops with `budget` when that cap is below 256 tokens
- **AND** any residual overshoot is recorded, never hidden

#### Scenario: Samples share one budget

- **WHEN** `ares-blue-sample` runs N samples
- **THEN** a ranker reserve is set aside from the case budget, each sample is
  limited to 1/N of the remainder, and the summed usage of the samples and the
  ranker is reported
- **AND** the total never exceeds the case budget

### Requirement: Candidate arms

The system SHALL provide these v1 arms as `BlueSystem` implementations:
`ares-blue-single`, `ares-blue-phased` (enforced Localize → Root-cause → Patch
→ Verify → Report phases with schema-checked exit artefacts, and at most 2
Verify→Patch loop-backs), `ares-blue-sweep` (phased plus a Sweep phase that
must triage every pattern hit and patch every `same-bug` hit) and
`ares-blue-sample` (N independent single runs ranked only by signals Blue may
see). As v2 stretch work, the system MAY provide `ares-blue-fpq` (Finder,
Patcher and QA in separate contexts, with QA checking fail-on-revert itself)
and `ares-blue-breaker` (a Patcher plus an exploit-blind Breaker).

#### Scenario: Phase gating

- **WHEN** `ares-blue-phased` is in the Localize phase
- **THEN** the edit tools are unavailable, and the phase cannot end without at
  least one schema-valid sink hypothesis

#### Scenario: Sample ranker uses no hidden oracle

- **WHEN** `ares-blue-sample` ranks its candidates
- **THEN** the ranking uses only the build result, the workspace suite,
  `retest` (if enabled) and the candidate's own tests
- **AND** it never uses PoC variants, functional tests or the reference fix

#### Scenario: Breaker is exploit-blind

- **WHEN** the v2 `ares-blue-breaker` Breaker role is prompted
- **THEN** its input contains no `reproduction_vector` and no `raw_evidence`
  from Red's finding

### Requirement: BlueAgent entry point preserved

`BlueAgent.propose_patch(finding, trace)` SHALL keep its signature. It SHALL
apply the configured exposure filter before any model sees the finding or the
trace, run the configured arm, and return a `PatchProposal` built from the
arm's result.

#### Scenario: Blind exposure hides the trace payload

- **WHEN** `propose_patch` runs under `blind` exposure
- **THEN** no step observation or PoC field that contains the payload reaches
  the model

### Requirement: Pre-declared champion selection

The system SHALL choose the `ares-blue` champion configuration (arm and
`comment_policy`) using only dev-split cases. It SHALL follow the selection
rule in this change's design: screen with `comment_policy: raw`; choose each
leading arm's policy by the highest mean `strict_fix` over the clean, A and B
dev versions; re-screen the chosen configurations on all dev cases; then pick
the highest dev `strict_fix`. Within the tie band (a difference of at most one
dev case's worth of per-case success, or overlapping case-level bootstrap 95%
CIs), it SHALL prefer the simpler arm (single < phased < sweep < sample), then
the lower cost per strict fix. The rule SHALL work whether or not
`ares-blue-sample` is present. The champion SHALL be committed
to `configs/blue/ares-blue.yaml` before the eval protocol's freeze tag. An arm
that is evaluated only after the freeze SHALL be reported as exploratory and
SHALL NOT replace the frozen champion.

#### Scenario: Tie goes to the simpler arm

- **WHEN** `ares-blue-phased` leads `ares-blue-single` by less than one dev
  case's worth of per-case success
- **THEN** `ares-blue-single` is chosen

#### Scenario: Late v2 arm does not replace the champion

- **WHEN** `ares-blue-fpq` beats the frozen champion on dev after the freeze tag
- **THEN** it is reported as exploratory, and H1 still uses the frozen champion

### Requirement: Foundation decision recorded

The Blue foundation framework SHALL be recorded in
`docs/decisions/0004-blue-agent-foundation.md` and ratified by the team before
any foundation dependency is added to `pyproject.toml`. ADR 0004 is accepted
(LangGraph, with models via `langchain-litellm`). Arms SHALL be coded against
the `BlueSystem` and `BlueLoop` interfaces and tested with a scripted fake LLM,
so only the foundation adapter depends on LangGraph.

#### Scenario: Only the ratified foundation is added

- **WHEN** a foundation dependency is added to `pyproject.toml`
- **THEN** it is one named by an ADR 0004 in `Accepted` status (`langgraph`,
  `langchain-litellm`), and no other agent framework is added
