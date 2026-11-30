# Blue v2 progress (openspec change `add-blue-v2-budget-efficiency`)

Resume note for the implementing agent (updated per task group). No model runs, no pushes,
no tags. Held-out rule: never read the XBEN case tree, fresh HTB or private cases, or anything
`labs/blue/heldout_cases.yaml` names.

Environment: `.venv/bin/python -m pytest ...`, `.venv/bin/ruff check .`,
`openspec validate --all --strict`. Baseline before this change: `tests/blue` 536 passed;
`ruff check .` has errors only in the other session's untracked `jr.py`.

## Done

- 0.1 pins: `configs/blue/v2/frozen-pins.json`, `tests/blue/test_frozen_pins.py`.
- 0.2 toolchain measurement: `labs/blue/tools/measure_toolchain.py`,
  `tests/eval/blue/test_measure_toolchain.py`, record `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`
  (live run in the dotnet8 sandbox, `--network none`, synthetic fixtures, no model).
  Findings: `dotnet` restore, build and test all fail in 0.12 to 0.24 s with an identical
  prefix (IOException on `NuGet-Migrations`: the read-only sandbox home); `mvn`, `gradle`,
  `go`, `cargo`, `make` are absent (exit 127, about 0.05 s); `pytest` and `npm` also succeed
  and their fast failures depend on the code. Decision: the guard's family list is
  `dotnet msbuild mvn gradle go cargo make`; `pytest tox npm pnpm yarn` are NOT in it (an
  edit can change their failures, so the family rule would be a false positive: spec
  deviation, see below). `fast_fail_s` measured max 0.24 s (recommended 0.5), kept at the
  design's 1.0 (the knob was removed later, see Coder 3); `family_threshold` 2.
- 0.3 held-out register: `labs/blue/heldout_cases.yaml` (DEFAULT, `confirmed: false`),
  `tests/blue/test_heldout_isolation.py`.

- 1.1 `V2Config` + `load_v2_config` (`src/ares/blue/config.py`, additive; `load_config` returns a
  `V2Config` for a v2 arm file so `--blue-config configs/blue/v2/` works without touching
  `cli.py`), `configs/blue/v2/ares-blue-v2{,-sweep}.yaml`, `tests/blue/test_v2_config.py`.
- 1.2 `ROLE_V2`, `system_prompt_v2` (`prompts.py`, additive), `tests/blue/test_prompts_v2.py`.
- 1.3 `src/ares/blue/tools/v2_diag.py`, `tests/blue/tools/test_v2_diag.py` (+ protocol schema
  snapshot `tests/blue/fixtures/protocol_schema_snapshot.json`, recorded before any v2 code).
- 1.4 registry: `V2_ARMS`, `REAL_ARMS`, `v2_config`, `config_identity` in
  `src/ares/eval/blue/arms/__init__.py`; `src/ares/blue/arms/v2_build.py` (stub arms raising
  `NotBuiltError` until 5.1/5.4); `tests/eval/blue/test_v2_registry.py`.
- 1.5 `configs/blue/v2-study/{budget,ceilings}.yaml`, `tests/eval/blue/test_v2_study_budget.py`.

- 2.1-2.3 `src/ares/blue/tools/guard.py` (normaliser, read-only classifier, family detector,
  `Guard`, `guard_exec_tools` over `shell`/`run_tests`), tests `test_guard_parse.py`,
  `test_guard_repeat.py`, `test_guard_family.py`; shared fakes `tests/blue/v2fakes.py`.
- 2.4 `src/ares/blue/tools/edit_v2.py` (`noop_guard_edit_tools`), `test_edit_v2.py`.
  Wiring of the wrapped tools into the arm is task 5.1 (`guard_exec_tools(ctx, tools, guard)` then
  `noop_guard_edit_tools(...)` on the dict `toolkit(ctx)` returns, before `open_run`'s loop is built).

- 3.1 `src/ares/blue/tools/read_many.py`, `test_read_many.py`.
- 3.2-3.7 graph core `src/ares/blue/tools/code_graph/` (`model`, `facts`, `roles`, `conventions`,
  `build`, `queries`, `extract_python` (ast), `ts_collect` (tree-sitter, lazy via `ts_support`),
  `extract_lexical` (regex fallback)). Synthetic fixtures `tests/blue/fixtures/graph_core/`
  (app, siblings, csharp, java, ts, php), expected sets `tests/blue/graph_expected.py`, helpers in
  `tests/blue/v2fakes.py`. Tests `test_code_graph_{core,python,lexical,ts,csharp,java,php}.py`.
  tree-sitter is the pinned extra `graph` in `pyproject.toml`; the suite passes WITHOUT it (4
  tests skip, `tree_sitter_installed()` guard) and WITH it (a scratch venv; 923 passed). The
  no-extra path is also tested with the extra installed via `block_tree_sitter`.
  Open question 4 decided (3.7): PHP uses the same tree-sitter walker (the grammar is a cheap
  binary wheel), the lexical extractor otherwise.
- 3.8-3.11 `src/ares/blue/tools/graph_query.py` (find, neighbors, routes_touching,
  unguarded_routes, siblings, outline), tests `test_graph_query_*.py`.
- 3.12 `src/ares/blue/tools/repo_map.py`, `test_repo_map.py`.

- 4.1 `src/ares/blue/arms/v2_common.py` (`v2_finish`, `limit_stop_kind`) and
  `src/ares/eval/blue/v2_limits.py` (`derive_limit_kind`), `tests/blue/tools/test_limit_delivery.py`
  (tests/blue/conftest.py now also puts tests/blue/arms on sys.path for `armkit`).
- 4.2 `src/ares/eval/blue/v2_runstats.py` (recorder, `MeteredLLM`, `TimedSandbox`, sidecar
  `v2_runstats.jsonl`, cost watch), default-off hook in `src/ares/eval/blue/run.py`
  (`RunConfig.runstats`, 18 lines), `CostCeilingReached` added to `errors.CONTENT_TYPES`,
  `tests/eval/blue/test_v2_runstats.py`. The baseline IS wrappable identically: through its
  `settings["baseline_completion"]` injection point around `litellm.completion` (mini-swe-agent's
  own `_query` differs only by a hint appended to an `AuthenticationError` message that is never
  recorded), so the pinned module is untouched and the token-ceiling fallback is not needed.
  Wiring of the `ares eval blue` CLI to `RunConfig.runstats` needs `src/ares/cli.py`: NOT done
  (the other session owns it); needs a flag there, see blockers.

- 5.1 `src/ares/blue/arms/v2.py` (`V2Arm`), `v2_common.py` (`open_v2_run`, `V2Run`; the v2
  counterpart of `open_run`, composes the frozen toolkit), `v2_build.py`; tests
  `tests/blue/arms/test_arm_v2.py` (+ helpers `tests/blue/arms/v2kit.py`). `graph_query`'s row
  cap argument is `max_rows` (not `limit`) so no tool schema reads as a budget statement.
- 5.2-5.3 `src/ares/blue/arms/v2_sweep.py` (`V2SweepArm`: Analyze, Sweep, Patch, Verify and
  Report; capped `sweep_query`, tolerant `finish_sweep`, complete refusals, verified
  `resolved_elsewhere` via `verify_relation`); tests `test_v2_sweep_phases.py`,
  `test_v2_resolved_elsewhere.py`.
- 5.4 `test_arm_v2_sweep.py`; the five-arm sidecar test is in `tests/eval/blue/test_v2_runstats.py`.
  Fixes found while writing them: nested Python functions were not collected, and a guard whose
  NAME says "owner" was not promoted to its definition.

- 6.1 `labs/blue/tools/real_analysis.py` parametrised (`StudySpec`, `REAL_JR`, `V2`, `analyse`,
  `render`, `main_v2`, `complete_cases`, `v2_outcome_for`); `main` (REAL-JR) unchanged. REAL-JR
  per-case tables reconstructed from the published aggregates reproduce 3/27 vs 7/27, p = 0.2845.
  `tests/eval/blue/test_v2_analysis.py`.
- 6.2 `labs/blue/tools/v2_summary.py`, `tests/eval/blue/test_v2_summary.py`.
- 6.3 `labs/blue/tools/v2_lint.py` (register, confirmatory/dev/round/freeze checks; the dev log
  `labs/blue/V2_DEV_LOG.md` lists rounds as machine-readable blocks with a run-id digest, so no
  case names enter the repository), `tests/eval/blue/test_v2_lint.py`.
  NOTE: run `tests/blue` and `tests/eval/blue` in SEPARATE pytest invocations (both have a
  `conftest.py` that tests import by name); the full `pytest` run is fine.

- 0.5 (added by the coordinator) harness fix: `SANDBOX_ENV` in `src/ares/eval/blue/sandbox.py`
  (HOME=/tmp and caches on the container tmpfs, every arm identically), `tests/eval/blue/
  test_sandbox_home.py`, new `dotnet-nopkg` probes in `labs/blue/tools/measure_toolchain.py`,
  re-measured record under `after_home_fix` in `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`.
  RESULT: dotnet still fails with the `NuGet-Migrations` named mutex; bisected to `--read-only`
  alone (see the record); UNRESOLVED, the user decides (drop `--read-only` for the arm
  container, or find the path .NET needs). Pre-registration disclosure: the environment change
  applies to every arm equally and predates tuning (design §2.7, spec "Identical sandbox
  environment"). Unrelated: `tests/eval/blue/test_compose_backend.py::
  test_an_infra_error_during_retest_aborts_the_run` (the other session's file) fails with
  `No module named bluefakes` when run alone; not touched.

- 0.5b (Coder 2, 2026-11-29) dotnet works under the read-only root: strace bisect found .NET's named
  mutexes keep files under `$XDG_RUNTIME_DIR` else the PASSWD home (read-only `/root`, or no entry for
  the host uid), ignoring `$HOME`. `SANDBOX_ENV` now sets `XDG_RUNTIME_DIR=/tmp` and
  `DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK=1`: NO new mount, root stays `--read-only`, same for every arm.
  Package-free restore/build/run succeed (0.5 to 1.3 s); a project with a PackageReference still
  fails offline (`NU1301`, about 12 s per call, no NuGet cache in the image; not changed, no network).
  Record `after_xdg_runtime_dir_fix` in `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`; measurement fixtures
  now carry a valid `.sln` (before, dotnet found no project and exited 0). Commit e8ef05b.
- 0.6 (2026-11-29) NuGet cache and build-server fix, all arms identical, no network/mount/protected-path
  change, root still `--read-only`: (1) `SANDBOX_ENV` no longer sets `NUGET_PACKAGES`: the 0.5 override
  hid the image's baked offline cache (`/opt/nuget/packages`), so every restore with a PackageReference
  failed `NU1301` after 12 to 23 s; (2) `MSBUILDDISABLENODEREUSE=1` + `UseSharedCompilation=false`: resident
  MSBuild nodes and the Roslyn server accumulated in the 2 GiB container and repeated edit-build cycles
  slowed (10 to 36 s) then timed out (found while verifying; 6 cycles now 13 to 28 s, none slow); (3) a
  case family's own MSBuild switch (skip a post-build generator tool that is not in the cache) is an `ENV` in
  THAT family's private image (kept in the private tree, documented in its Dockerfile there; local image
  re-tagged by an offline ENV-only layer, the old image kept as `:pre-skiptypegen-aa23045fcc27`). Verified
  with `--network none`: restore, build and test of the case family's unit-test project exit 0 on every
  repeat (1549 tests, 6 failures that are the project's own, toolchain-independent). Record
  `after_nuget_cache_fix` in `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json` (recommendation unchanged:
  fast_fail_s 1.0, same family list); tests in `tests/eval/blue/test_sandbox_home.py`; erratum in
  `labs/blue/REAL_PROGRESS.md`. OPEN: 6 failing tests in that unit-test project (check against the case
  oracle's unit command); `RestoreSources`-style properties were not needed. Disclosure item for
  `V2_PRECOMMIT.md` with 0.5/0.5b.
- 6.4 (cdb0561) `src/ares/eval/blue/v2_order.py` + default-off `RunConfig.rotate_arms` in `run.py`,
  `labs/blue/tools/v2_preflight.py` (reads the amendment's `<!-- v2-run-pin: {...} -->` block, task 9.2),
  `tests/eval/blue/test_v2_preflight.py`, `test_v2_run_order.py`.
- CLI (2f1e4bb) approach chosen: a PATCH, `labs/blue/v2_cli.patch` (`--runstats CEILINGS_YAML`,
  `--rotate-arms`), against the committed blob named in its header; `src/ares/cli.py` was not edited.
  The loader `load_runstats_config` lives in `v2_runstats.py`. `tests/eval/blue/test_v2_cli_patch.py`
  applies the patch to that blob and runs the flag path on stubs (and against the real cli.py once
  applied). The other session has since committed cli.py (31a5563): `git apply --check` passes now.
  APPLIED (Coder 3, 7abff17): `src/ares/cli.py` had no uncommitted changes; ruff, mypy and
  `test_v2_cli_patch.py` + `test_run_eval.py` pass.
- 8.1 tooling (no frozen.json): `labs/blue/tools/v2_freeze.py` (`write` refuses unless the gate computed by
  `v2_gate.py` holds (see Coder 3 below; a `"gate_held"` flag is no longer read), `check_freeze` passes,
  the tree is clean and no freeze exists;
  `verify` recomputes the v2 config, prompt, tool-schema, budget and ceilings hashes), the preflight's
  `check_frozen_file`, `tests/blue/test_v2_frozen.py`. `frozen.json` is written only after the live
  dev gate (7.x).

## Spend amendment (coordinator, from the user's DeepSeek balance of about 16 USD)

Applied to the spec, `configs/blue/v2-study/budget.yaml` and the tests: per-run token ceiling
**1,700,000** (not 3,000,000), so each attempt's worst-case reservation is **2.04 USD**; dev cap
**6.00 USD**, confirmatory cap **9.00 USD**. Consequences stated in design §11 (not hidden):
admitted spend is cap minus 2.04, i.e. 3.96 dev and 6.96 confirmatory. At planning rates the dev
cap affords smoke + reference pass + ONE round (3.56), not the ablation or a second round; the
confirmatory cap admits about 11 complete cases at the planning rate (12 need 7.45, so a cap of
at least 9.50, or measured costs about 7% under planning), so the 12-case minimum for a claim
is NOT affordable as things stand: the user decides (raise the cap or a declared descriptive
study) before the amendment is committed (spec scenario "A cap that cannot cover the planned
cases").

## Coder 3 (2026-11-29): the eight review findings, all fixed and committed

1. Guard family rule keyed on an error SIGNATURE, not duration (fbc2f52): `command-not-found` (exit 127 or
   `cmd: command not found` naming the toolchain itself, or a bare 127 when it was the only command),
   `NU1301`, `NETSDK1004`, `missing-sdk`, `read-only-filesystem`, `no-network`; 2 identical signatures of one
   family close it; model-caused errors (CS1002, failing tests) never count. `fast_fail_s` is GONE from
   `V2Config`, the guard and the yaml files (a stale key is rejected). Signatures that depend on the project
   (NU1301, NETSDK1004, no-network) reopen the family once after the next successful edit/write. FAMILIES is a
   wider list (dotnet, npm, pytest ... are candidates again; only a signature closes). Residual false positive:
   `dotnet build --no-restore` twice (NETSDK1004) closes dotnet until an edit (design 4.3). Spec, design 4.3,
   tasks 1.1/2.3 and the proposal were updated to match.
2. Pipe masking (same commit): for a command whose status can be hidden (an unquoted `|`, `;` or line
   break, no here-document) the guard also reads the OUTPUT for a failure signature (`Build FAILED`, `error
   CS`, `command not found`, traceback, `N failed`, `npm ERR!`...). The command, its exit code and its output
   are untouched. Limit: a failure whose text is not on the list stays invisible behind a pipe.
3. tree-sitter (fa29bdb): the pinned extra (tree-sitter 0.27.0 plus five grammars) is INSTALLED in `.venv`.
   `v2_preflight.check_graph_extractor` refuses a launch whose arm has `graph_extractor: auto` and a missing
   grammar for a language of the study (pin key `graph_languages`, default every tree-sitter language) or an
   installed package that differs from the pinned extra. Tests pass WITH the extra and WITHOUT it (checked
   by blocking `import tree_sitter`: 4 skips, all else passes). THE AMENDMENT'S PIN BLOCK SHOULD LIST
   `graph_languages` (task 9.2); omitted, every language must be installed.
4. CLI patch (7abff17): applied; cli.py had no uncommitted changes.
5. Freeze gate (eedc45b): `labs/blue/tools/v2_gate.py` computes parts (a) to (e) from the run data
   (per-case strict_fix vs the frozen sweep; time-limit hits from the sidecar, a missing row is an error;
   tamper from the records; the v2 tool tests run in one pytest call; rounds counted from the dev log).
   `v2_freeze.py write` uses it; `frozen.json` records the aggregates (no case ids). A `gate_held` flag in a
   round block is not read, and a block that claims it over data that does not hold it is reported. CLI:
   `v2_gate.py --dev-runs DIR...`.
6. `resolved_elsewhere` (2646934): the cited line must be a real code change (`changed_line_kind` in
   `v2_sweep.py`): not a comment or blank line, not a whitespace-only or comment-only edit, not a hunk context
   line. A pure deletion can only be cited by the removed line's old number when that number is not also an
   unchanged line of the edited file (conservative). The frozen `sweep.py` is untouched.
7. `real_analysis.py` (9126c06): the v2 study (`StudySpec.requires_sidecar`) raises `MissingSidecarError`
   (and `main_v2` prints REFUSED, exit 2) when the sidecar is missing or lacks a run; no fallback to the arm's
   `budget_exhausted`. REAL-JR is unchanged.
8. Isolation lint (f5f5996): every non-`test_` helper under `tests/blue` (v2fakes, v2kit, graph_expected,
   conftests, fakes), `real_analysis.py`, the patch and the shared modules the change extended are scanned.

Checks at the end of this round: `ruff check` on `src tests labs configs` (jr.py excluded: not ours), mypy
`src/ares`, `openspec validate --all --strict`, `tests/blue` (all pass, with and without the extra),
`tests/eval/blue` (the same 19 pre-existing failures only).

## Coder 5 (2026-11-29): QA-2 low findings and the held-out register

- The three low findings are fixed (details in V2_QA_NOTES.md): gate completeness ("incomplete round"),
  `resolved_elsewhere` string and comment-body edits (`v2_codediff.py`), F3 parsing of surefire, jest and
  unittest.
- 0.3/0.4 held-out register: `labs/blue/heldout_cases.yaml` now carries the candidate rows, built from
  metadata only (manifests, registries, the verification record, git messages; no case directory was
  opened). STILL `confirmed: false`. Fresh candidates 9, with a validation record 8, against the
  12-case minimum for a claim: a SHORTFALL of 4. The other pilot cases of the public family have no grader
  or record yet, and the user's new private and HTB cases are not registered in any registry yet (nothing
  to read): register and validate them, then update the rows (a test checks rows against registries).
- Register fix found on the way: the four private dev variants matched the private-id pattern and were
  not in the exposed list, so a dev run on them was refused as "held-out" and a confirmatory list could
  include them. The register has `allow_ids` for them, `v2_lint.seen_ids()` feeds the confirmatory and
  preflight checks, and the id pattern is now case-insensitive (the manifest spells public ids in lower
  case). `tests/eval/blue/test_v2_heldout_register.py`.

## Coder 6 (2026-11-30): tuning round 2 changes (v2 arms only; no run, no frozen.json)

Five commits (de25eab, 8820515, 375e6f9, dfa6e84, 2077e76), each logged with rationale and trace evidence in
`labs/blue/V2_DEV_LOG.md` ("Tuning round 2": T2.1 to T2.5). The frozen pins pass; `loop.py`, the frozen arms and tool schemas are
untouched. Round count is still 1 of 3 (these are changes, not a round).

1. Repeat guard: `tools/tree_hash.py` fingerprints the tracked and untracked tree; the epoch moves on a real file change; a repeat is
   an identical call with an identical result (first repeat runs, the next is answered); a call that may write a file ends the memory
   of other commands (a /tmp probe rewrite is run again).
2. Context compaction: `blue/context_v2.py` (`CompactingLLM`) wrapped around the model client in `open_v2_run`; last 4 to 5 observations
   whole, older stubs, oldest one line; user messages and `finish_*`/`submit` pinned. Config `compaction`, `compaction_keep_full`.
3. Tamper: prompts (`SUBMIT_INSTRUCTION_V2`, `V2_SWEEP_SUBMIT`, `ROLE_V2`) and `tools/finish_v2.py` (new test files stripped, skip
   markers refused, bounded, never a protected path, limit stops untouched). Config `finish_step`.
4. Variant: class-at-the-sink text in `ROLE_V2` and the sweep Patch/Verify goals; `submit` refused once until 2 code-running commands
   ran since the last edit (`variant_probes`, `guard.runs_code`, `Guard.probes_since_edit`).
5. Graph first: `tools/graph_first.py` (`graph_first`), Analyze/ROLE text, `repo_map: true` plus `build_route_table`.

Test notes: arm tests use `tests/blue/arms/v2kit.v2cfg` (probes, graph gate and repo map off) except in `test_variant_probes.py`,
`test_graph_first.py`; `labs/blue/tools/v2_freeze.py` scripted runs include two probe commands. Class defaults equal the shipped yaml
values (a run without `--blue-config` gets the same mechanisms). `v2_summary.py` keeps its own "repeated call" definition.
Spec: new requirement "Round-2 tuning mechanisms" and the guard requirement/design 4.1 updated.
Next: the user decides on round 2 (about 1.5 USD for the two v2 arms over 27 runs each, as round 1; 2.879 USD left in the dev ledger).

## Coder 7 (2026-11-30): tuning round 3 changes (v2 arms only; no run, no spend, no frozen.json)

Diagnosis of round 2's no-edit read loops (offline, from the stored traces; counts in `labs/blue/V2_DEV_LOG.md`, "Tuning round 3"; script and
per-run table in the private root `round3-diag/`): 90% of the extra tool calls (1,446 of 1,605) were re-reads of a window T2.2's compaction had already cut
to a stub; the graph-first gate cost 5 refused calls (none in a loop run); the probe requirement at most about 106 calls and 5 refused submits.
Standing user rule: Blue never attacks. Changes (T3.1 to T3.5), commit message carries the check results:

1. T3.1: no probe requirement and no attack text. Gone: `variant_probes`, `Guard.probes_since_edit`, `guard.runs_code`, the finish step's probe reminder, the
   `probe_refusals` counter. `ROLE_V2`, the sweep Verify goal and the submit instructions forbid attack, exploit, variant and PoC scripts (not even against the
   workspace's own sandbox) and send the agent to search, graph_query and the repository's own tests and build. Class-at-the-sink text kept.
2. T3.2: `compaction: false` (class default and both yaml files). `CompactingLLM` and its tests are unchanged; tests that need it pass `compaction=True`.
3. T3.3: graph-first kept (harmless). T3.4: `tools/progress_nudge.py`, config `no_progress_nudge: 30` (0 off), diagnostics `tuning.progress_nudge.nudges`.
4. T3.5: T2.1, T2.3 and the QA fixes kept. `tests/blue/arms/v2kit.v2cfg` now also turns the nudge off (`no_progress_nudge=0`).
   Tests: `test_round3_no_attack.py` (was `test_variant_probes.py`), `tools/test_progress_nudge.py`.
5. Replay estimate (not a measurement): about 33 to 35 model calls and 0.028 to 0.030 USD per run over the two arms (round 1: 30.5 and 0.0276; round 2: 53.3 and
   0.0731); a 54-run round about 1.5 to 1.6 USD. The dev ledger has 0.26 USD of admitted spend left under the 9.50 cap: round 3 needs a cap decision from the user.
   Round count stays 2 of 3 (these are changes, not a round).

## Next (handoff, exact order)

1. (done) the CLI patch is applied (7abff17).
2. Everything left needs the user or live runs: 0.4 (private; fresh-case count), 7.1-7.5 (dev ledger
   approval, 6.00 USD cap, live), 8.1 `frozen.json` (after the gate: `v2_freeze.py write`), 9.1
   `V2_PRECOMMIT.md` (disclose 0.5/0.5b, the spend consequence of design 11, the pin block of 9.2),
   9.2, 10.x, 11.1.
3. (resolved by Coder 3) the family rule now recognises NU1301 and the other environment signatures; there
   is no duration knob. For 9.2: list `graph_languages` in the pin block.
4. Before the end: the FULL suite once, `ruff check .` (only the other session's `jr.py` may fail),
   `mypy src/ares`, `openspec validate --all --strict`.

## Queued items status

- **1.7M token ceiling (user spend decision): DONE** (spec, design §2.2/§11, tasks, budget.yaml,
  test; reservation 2.04 USD; caps 6.00 dev and 9.00 confirmatory). Consequence stated in
  design §11: one dev round fits the 6.00 cap, and 12 confirmatory cases do NOT fit 9.00 at the
  planning rates (about 11 complete cases): the user must decide before the amendment.
- **Sandbox writable HOME (task 0.5) and dotnet (0.5b): DONE** (`XDG_RUNTIME_DIR=/tmp`, root still
  read-only). See 0.5b above. Task 0.6 then fixed the offline NuGet cache (the global override hid it) and
  the resident build servers: offline restore, build and test work for a case family whose image carries a cache.

## Key paths

`src/ares/blue/arms/{v2,v2_sweep,v2_common,v2_build}.py`, `src/ares/blue/tools/{guard,edit_v2,
read_many,graph_query,repo_map,v2_diag}.py`, `src/ares/blue/tools/code_graph/`,
`src/ares/eval/blue/{v2_limits,v2_runstats}.py`, `labs/blue/tools/{real_analysis,v2_summary,
v2_lint,measure_toolchain}.py`, `configs/blue/v2/`, `configs/blue/v2-study/`, tests under
`tests/blue/{tools,arms}` and `tests/eval/blue/test_v2_*.py`. tree-sitter scratch venv (optional,
outside the repo): `.../scratchpad/venv-ts`.

## Known failing tests that are NOT v2 (do not chase)

`pytest tests/eval/blue` shows 19 failures (test_corpus, test_cases, test_htb_cases,
test_exposure_tiers, test_private_registry, test_champion_frozen). The same 19 fail on a clean
checkout of the base commit ca8d55f (measured), so they predate this change. Every v2 test
passes, in its own directory run and in the full run.

## Uncommitted state

The other session's files (listed in the task) are untouched. Coder 2's work is committed in
pathspec commits (e8ef05b, cdb0561, 2f1e4bb and the 8.1-tooling commit that carries this note).

## Blockers and open items for the user

- CLI hook: applied (7abff17).
- 0.3: the user has not yet confirmed the held-out register (rows built; `confirmed: false`).
- 0.4 (private): fresh-case supply, re-derived 2026-11-29 from metadata only (register
  `labs/blue/heldout_cases.yaml`, still `confirmed: false`): confirmatory 6 validated of the 12
  minimum (shortfall 6); 1 pending validation; 2 XBEN in the saturated slice only (never H1/H2); the
  other 10 XBEN have no validation record. No new private-second-family or HTB candidate exists. Even
  if all 10 XBEN validate they stay saturated-slice, so the confirmatory set reaches 7 at most
  (with the pending one) without new fresh cases. The user rules: descriptive study (design 10.3
  item 2) or build more fresh cases.
- Tasks 7.x, 8.1, 9.x, 10.x, 11.1 need scored or LLM runs, a held gate or the fresh cases:
  not started.

## Spec deviations (so far)

- Guard family rule: first a trimmed duration rule (0.2 measurement), then (QA 2026-11-29) `dotnet` removed
  after two fast compile errors closed it live; SUPERSEDED by Coder 3: the rule is keyed on environment
  error signatures (design 4.3), the list is wide, a duration decides nothing. `normalise_command` keeps
  line-leading indentation (a here-document script differing only in indentation is a different command).
  See labs/blue/V2_QA_NOTES.md.

## Round 3 runner: DONE (2026-11-30), gate NOT HELD (round 3 of 3, the last allowed round)

Round 3 ran from the detached worktree at 505a63d (clean), the two v2 arms, the nine exposed dev cases, 3 repetitions, `--runstats`, `--rotate-arms`, dev cap 11.00 (amendment recorded in
`labs/blue/V2_DEV_LOG.md`). 54 of 54 runs complete. A provider HTTP 500 aborted the public invocation once (one run, three errored attempts, 0.0025 USD, no reservation charged); the same
launcher was re-run in the same out-dirs and re-ran the aborted cell as incomplete (never scored). Results, the gate table, the failure patterns and the spend are in the dev log's round-3 block.

- strict_fix (round 1 -> 2 -> 3): `ares-blue-v2` 13 -> 9 -> 8 of 27 (public 4 -> 5 -> 4 of 15, private 9 -> 4 -> 4 of 12); `ares-blue-v2-sweep` 14 -> 10 -> 11 (public 3 -> 6 -> 2, private 11 -> 4 -> 9).
- Gate: (a) NOT MET (v2-sweep 11 vs frozen sweep 12; 0 regressed cases), (b) held, (c) held (0 tamper), (d) held, (e) held (3 of 3). Nothing frozen; `frozen.json` not written. The decision is the coordinator's.
- Spend: round 3 1.263 USD of scored runs (1.295 with errored attempts); dev ledger 8.493 USD settled over 254 attempts against the 11.00 cap.
- Private evidence (per-run tables, traces, `round3-all`, gate and summary outputs) is under `$PRIV/v2-dev/`.
