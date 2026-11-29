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
  design's 1.0; `family_threshold` 2.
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
- 6.4 (cdb0561) `src/ares/eval/blue/v2_order.py` + default-off `RunConfig.rotate_arms` in `run.py`,
  `labs/blue/tools/v2_preflight.py` (reads the amendment's `<!-- v2-run-pin: {...} -->` block, task 9.2),
  `tests/eval/blue/test_v2_preflight.py`, `test_v2_run_order.py`.
- CLI (2f1e4bb) approach chosen: a PATCH, `labs/blue/v2_cli.patch` (`--runstats CEILINGS_YAML`,
  `--rotate-arms`), against the committed blob named in its header; `src/ares/cli.py` was not edited.
  The loader `load_runstats_config` lives in `v2_runstats.py`. `tests/eval/blue/test_v2_cli_patch.py`
  applies the patch to that blob and runs the flag path on stubs (and against the real cli.py once
  applied). The other session has since committed cli.py (31a5563): `git apply --check` passes now.
  TO DO by the coordinator: `git apply labs/blue/v2_cli.patch`, then ruff, mypy and
  `tests/eval/blue/test_run_eval.py`, commit.
- 8.1 tooling (no frozen.json): `labs/blue/tools/v2_freeze.py` (`write` refuses unless the last dev-log
  round block has `"gate_held": true`, `check_freeze` passes, the tree is clean and no freeze exists;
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

## Next (handoff, exact order)

1. Coordinator: apply `labs/blue/v2_cli.patch` (see above) now that cli.py is committed.
2. Everything left needs the user or live runs: 0.4 (private; fresh-case count), 7.1-7.5 (dev ledger
   approval, 6.00 USD cap, live), 8.1 `frozen.json` (after the gate: `v2_freeze.py write`), 9.1
   `V2_PRECOMMIT.md` (disclose 0.5/0.5b, the spend consequence of design 11, the pin block of 9.2),
   9.2, 10.x, 11.1.
3. Open design question for the user (not decided): after 0.5b `dotnet` is a SLOW environment failure
   (about 12 s per restore/build/test with a NuGet package, NU1301), not an instant one, so the guard's
   family rule (`fast_fail_s` 1.0) no longer covers it; the repeat guard still stops identical repeats.
   Whether the family rule should recognise the NU1301 signature is a design change.
4. Before the end: the FULL suite once, `ruff check .` (only the other session's `jr.py` may fail),
   `mypy src/ares`, `openspec validate --all --strict`.

## Queued items status

- **1.7M token ceiling (user spend decision): DONE** (spec, design §2.2/§11, tasks, budget.yaml,
  test; reservation 2.04 USD; caps 6.00 dev and 9.00 confirmatory). Consequence stated in
  design §11: one dev round fits the 6.00 cap, and 12 confirmatory cases do NOT fit 9.00 at the
  planning rates (about 11 complete cases): the user must decide before the amendment.
- **Sandbox writable HOME (task 0.5) and dotnet (0.5b): DONE** (`XDG_RUNTIME_DIR=/tmp`, root still
  read-only). See 0.5b above; offline NuGet package restore remains impossible by environment.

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

- CLI hook: patch written (`labs/blue/v2_cli.patch`), not applied (the coordinator applies it).
- 0.3: the user has not yet confirmed the held-out register (default applies).
- 0.4 (private): fresh-case supply count is the user's to report.
- Tasks 7.x, 8.1, 9.x, 10.x, 11.1 need scored or LLM runs, a held gate or the fresh cases:
  not started.

## Spec deviations (so far)

- Guard family list trimmed to environment-bound toolchains by the 0.2 measurement (design
  §4.3 lists `npm pnpm yarn pytest tox` too; open question 3 and task 0.2 allow the list to
  change from the measurement).
- QA 2026-11-29: `dotnet` removed from the guard's family list (it runs since 0.5b; two fast
  compile errors closed it live, then a build that would pass was refused); `normalise_command`
  keeps line-leading indentation (a here-document script differing only in indentation is a
  different command). See labs/blue/V2_QA_NOTES.md.
