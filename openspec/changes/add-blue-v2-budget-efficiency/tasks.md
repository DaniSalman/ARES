# Tasks — add-blue-v2-budget-efficiency

> Restate authorization + scope at the top of any agent session that picks these
> up (AGENTS.md §8): benign, local work; targets are allowlisted local only
> (`docs/RULES_OF_ENGAGEMENT.md`); nothing here touches `src/ares/scope/`. Each
> task is one PR of at most about half a day. Every tool ships WITH its own test
> module (happy path plus guard and refusal paths); a tool task is not done
> without it. Tasks marked **(live)** call a model or Docker and need the user's
> explicit approval and a spend ledger first. No model runs on a confirmatory case
> before task 9.1 is committed. Tasks marked **(private)** touch private-case
> material that stays outside the repository (opaque ids only in the repo).
> Depends on `add-blue-eval-protocol` and `explore-blue-architectures` (the loop,
> toolkit and v1 arms, as implemented).
>
> **Held-out rule (design §10.5, spec "Held-out cases are not read"):** do NOT
> read, list, search, import or copy any held-out case file: `labs/xben/**`, the
> fresh HTB and private application cases the user is building, and anything the
> register `labs/blue/heldout_cases.yaml` names. Use synthetic fixtures and the
> exposed cases only. If a task seems to need a held-out file, STOP and ask a human.
>
> Coordination: do not edit `src/ares/cli.py`, `src/ares/eval/blue/{compose,xben,
> xben_case,xben_verify}.py`, the XBEN/compose tests, `labs/xben/**`,
> `labs/blue/manifest.yaml`, `labs/blue/private_cases.yaml` or
> `docs/RULES_OF_ENGAGEMENT.md` until the other session has committed them.
> Commit with an explicit pathspec, never `git add -A`.
>
> Order of work: implementation and dev tuning (sections 0 to 8) proceed NOW on
> the exposed cases only. The confirmatory run (section 10) waits until at least 12
> fresh cases with validated oracles exist.

## 0. Pins, measurement and isolation (no model)

- [x] 0.1 Record the golden pins BEFORE any v2 code lands. Add
      `tests/blue/test_frozen_pins.py` and `configs/blue/v2/frozen-pins.json`: for
      `ares-blue` (the champion config), `ares-blue-single`, `ares-blue-phased`
      and `ares-blue-sweep`, per comment policy the sha256 of the system prompt,
      the sha256 of the canonical tool-schema JSON and the transcript digest of a
      scripted `FakeLLM` run; for `baseline-harness` the sha256 of
      `src/ares/eval/blue/arms/baseline.py`, the pinned mini-swe-agent version and
      the rendered task template hash; the sha256 of `src/ares/blue/loop.py`,
      `configs/blue/ares-blue.yaml` and `configs/blue/dev-screen/budget.yaml` (the
      REAL-JR budget). The test fails on any difference and names the arm and the
      quantity.
- [x] 0.2 Measure the build-tool failures (no model, no Docker beyond the existing
      oracle container, `--network none`). Add `labs/blue/tools/measure_toolchain.py`
      and `tests/eval/blue/test_measure_toolchain.py`: run the build and test
      commands the diagnosis saw (restore, build, test of a .NET solution and of a
      Python and a Node tree) in the evaluation sandbox against a public or
      synthetic fixture and record exit code, duration and the first 200 characters
      of output per command. The output class and duration decide `fast_fail_s`,
      `family_threshold` and the family list (design §4.3) and whether the family
      rule is kept (open question 3). A private-case run of this tool is
      **(private)** and its numbers enter the repository only as aggregates.
- [x] 0.3 Ask the user for the held-out register and add the isolation lint. Create
      `labs/blue/heldout_cases.yaml` (path prefixes and opaque ids only, as the user
      gives them; until confirmed, the default of the spec applies: `labs/xben/` and
      every case directory not exposed and not already in the repository). Add
      `tests/blue/test_heldout_isolation.py`: it scans `src/ares/blue/**`
      (the v2 modules), `tests/blue/**` fixtures, `configs/blue/v2*/` and
      `labs/blue/tools/` for held-out prefixes and ids and fails on a hit; the
      register itself holds no content.
- [ ] 0.4 Track the fresh-case supply **(private)**. The user reports how many
      fresh held-out cases exist and how many have validated oracles; record only
      the count, the strata and the report types (junior or accurate) in the private
      addendum, never reading a case file. If fewer than 12 will exist, record that
      the study will be descriptive (design §10.3 item 2) and tell the user. Repeat
      before task 9.1; the confirmatory run starts only at 12 or more.

- [x] 0.5 Harness environment fix (added 2026-11-29 from the 0.2 measurement; applies to ALL
      arms identically, must be in place BEFORE tuning): the arm sandbox gets a writable,
      EPHEMERAL HOME and cache directories on its own `/tmp` tmpfs (`SANDBOX_ENV` in
      `src/ares/eval/blue/sandbox.py`), no network change, no protected-path change. Test:
      `tests/eval/blue/test_sandbox_home.py`. The first re-measure (`after_home_fix`): dotnet
      STILL failed on the named mutex `NuGet-Migrations`. Task 0.5b (2nd shift, strace bisect,
      record `after_xdg_runtime_dir_fix`): .NET keeps named-mutex files under `$XDG_RUNTIME_DIR`
      else the PASSWD home (read-only `/root`; no entry for the host uid), ignoring `$HOME`;
      `SANDBOX_ENV` now sets `XDG_RUNTIME_DIR=/tmp` (and `DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK`),
      with NO new mount: the root stays `--read-only`, no network or protected-path change, every
      arm identical. dotnet restore, build and run of a package-free project now succeed; a
      project with a NuGet package fails offline (`NU1301`, about 12 s per call, no package
      cache in the image): recorded, not changed. It is a disclosure item for `V2_PRECOMMIT.md`
      (task 9.1). Also: the dotnet probe fixtures now carry a valid solution (they measured
      nothing before).
- [x] 0.6 NuGet cache fix (added 2026-11-29 from the REAL-JR .NET diagnosis; all arms identical):
      `SANDBOX_ENV` no longer sets `NUGET_PACKAGES`. That override (task 0.5) pointed restore at an
      empty `/tmp` folder and hid the offline package cache a dotnet image bakes at
      `/opt/nuget/packages` (the image's own `ENV NUGET_PACKAGES`), so every restore of a project
      with a PackageReference failed with `NU1301` after 12 to 23 s. The read-only root, the
      network (`none`) and the protected paths are unchanged. A case-specific MSBuild switch
      (an MSBuild property that skips a post-build code generator, needed to build one private case
      family offline: the generator is a tool that is not in the cache, so the build fails otherwise) lives in THAT case's image `ENV`
      (private, outside the repository), never in the global environment: the harness stays
      case-agnostic. Also `MSBUILDDISABLENODEREUSE=1` and `UseSharedCompilation=false` (found while
      verifying): resident MSBuild nodes and the Roslyn server accumulated in the 2 GiB container
      and repeated edit-build cycles slowed, then timed out. Test: `tests/eval/blue/test_sandbox_home.py` (the global environment shadows no
      NuGet location and holds no MSBuild property; the image keeps declaring the cache). Re-measured:
      record `after_nuget_cache_fix` in `labs/blue/V2_TOOLCHAIN_MEASUREMENT.json`. REAL-JR erratum
      in `labs/blue/REAL_PROGRESS.md`. Disclosure item for `V2_PRECOMMIT.md` (task 9.1) with 0.5/0.5b.

## 1. Scaffolding

- [x] 1.1 Add `V2Config` in `src/ares/blue/config.py` (additive; `BlueConfig` and
      `ArmName` untouched) with the knobs of design §3 (`guard`, `graph`,
      `graph_extractor`, `repo_map`, `read_many_max_items`, `sweep_query_cap`,
      `family_threshold`; no budget field; `fast_fail_s` was dropped when the family rule
      moved to error signatures, design §4.3), and
      `configs/blue/v2/ares-blue-v2.yaml`, `ares-blue-v2-sweep.yaml`. Reject `model`,
      `temperature` and any budget field. Tests in `tests/blue/test_v2_config.py`.
- [x] 1.2 Add `ROLE_V2` and `system_prompt_v2(...)` to `src/ares/blue/prompts.py`
      (new names; `ROLE`, `system_prompt` unchanged). Tests in
      `tests/blue/test_prompts_v2.py`: no "smallest correct change"; RoE block, data
      rule and policy text precede the role; the report-as-hypothesis sentence is
      present; no mention of a budget, call count, time limit or reserve; the frozen
      prompt hashes still equal task 0.1's pins.
- [x] 1.3 Add `src/ares/blue/tools/v2_diag.py`: the diagnostics collector and the
      `[ARES v2 diagnostics]` note (design §9.1), plus `ares.v2.*` span attributes.
      Tests in `tests/blue/tools/test_v2_diag.py`: note shape, counters, no new
      `RemediationResult` field (compare with a recorded schema snapshot).
- [x] 1.4 Add the arm registration for both v2 names in
      `src/ares/eval/blue/arms/__init__.py` (`REAL_ARMS`) and the `V2Config`-to-arm
      builder, with stub arms that raise "not built" until 5.1 and 5.4. Tests in
      `tests/eval/blue/test_v2_registry.py`: names registered, `select.ARM_ORDER`
      and the champion files unchanged.
- [x] 1.5 Add the study budget files `configs/blue/v2-study/budget.yaml`
      (`max_wall_s: 1800`, `max_tool_calls: 300`, `max_tokens: 1700000`,
      `max_retest_calls: 0`, with a header justifying the values from the 301 s
      maximum, design §2.2) and `configs/blue/v2-study/ceilings.yaml`
      (`max_cost_usd: 0.50`). Tests in `tests/eval/blue/test_v2_study_budget.py`:
      the budget loads with `Budget.model_validate`; its `budget_hash` differs from
      the REAL-JR budget's; the worst-case reservation computed from it is 2.04 USD
      at the pinned dearer rate; `configs/blue/dev-screen/budget.yaml` is unchanged.

## 2. Fail-fast guard (`src/ares/blue/tools/guard.py`)

- [x] 2.1 Add the command normaliser, the read-only shell classifier and the
      build-family detector (design §4.1, §4.3). Tests in
      `tests/blue/tools/test_guard_parse.py`: normalisation cases; read-only
      allowlist including `find -exec` and redirections classed NOT read-only; family
      detection after `cd x &&` and `env VAR=1` prefixes; a fuzz of 200 random
      commands never raises.
- [x] 2.2 Add the repeat guard core and wrap `shell` and `run_tests` (design §4.1,
      §4.2): epochs, the "same failure as call N" observation with the enveloped
      first output line, charged as one call, timeout exempt, fail-open on internal
      error. Tests in `tests/blue/tools/test_guard_repeat.py` against a fake sandbox
      that counts invocations: repeat is not executed; an `edit` resets; `ls` does
      not; timeout runs again; a thrown guard error runs the call; `guard: false` is
      identical to the frozen tools.
- [x] 2.3 Add the family rule and the unsupported-`run_tests` rule (design §4.3,
      §4.4) with values from task 0.2. Tests in
      `tests/blue/tools/test_guard_family.py`: two identical environment error
      signatures (exit 127, `NU1301`, `NETSDK1004`, missing SDK) close the family across
      edits and across arguments whatever their duration; a model-caused error such as
      `CS1002` never counts; a signature that depends on the project reopens after an
      edit; a failure hidden by `| tail` is still seen (output signatures); a different
      family is unaffected; first `run_tests` refusal is shown in full, second is short;
      appearing test config resets it.
- [x] 2.4 Add `src/ares/blue/tools/edit_v2.py`: the no-op edit and write
      rejection in front of the frozen `edit`/`write` (design §4.5). Tests in
      `tests/blue/tools/test_edit_v2.py`: `old == new`, byte-identical `write`, CRLF
      file, charged as a call, no protected-write count, epoch not advanced;
      a real edit and a protected-path refusal behave exactly as the frozen tool.

## 3. Locating tools and the semantic application graph

- [x] 3.1 Add `src/ares/blue/tools/read_many.py` (design §5.1). Tests in
      `tests/blue/tools/test_read_many.py`: three items in one call; per-item error
      (missing, directory, `../escape`, symlink escape); shared cap with a
      continuation marker; `spotlight` envelope; `stripped-first` raw-read
      recording per item; exactly one call charged; 9 items refused.
- [x] 3.2 Add the graph core in `src/ares/blue/tools/code_graph/` (`model.py`,
      `build.py`, `roles.py`): the closed node and edge kinds with evidence and
      confidence, the file reader through the tool layer (`ToolContext`, the
      `search` skip rules and size caps), caps, partial and unavailable states,
      refresh-on-change, `graph_digest`, the per-language header, and the role
      classifier order (framework structure, base class, naming). Tests in
      `tests/blue/tools/test_code_graph_core.py` with a synthetic fixture under
      `tests/blue/fixtures/graph_core/`: node and edge model, determinism, partial on
      cap, unavailable on a forced error, refresh after an edit, config key names
      stored and values never, a parser exception degrading to the lexical path, and
      the no-leak tests: the package imports none of the case, oracle, retest or
      route-map modules, its builder takes only the workspace handle, and two
      workspaces differing only in an oracle-like file OUTSIDE the workspace have
      equal digests.
- [x] 3.3 Add the stdlib lexical (regex) extractor
      (`code_graph/extract_lexical.py`) and the Python extractor (`extract_python.py`,
      stdlib `ast`: Flask and FastAPI routes and `Depends` guards, Django `urls.py`,
      SQLAlchemy models, pydantic models, `execute(` sites, ownership guards) (design
      §5.2). Tests in `tests/blue/tools/test_code_graph_python.py` and
      `test_code_graph_lexical.py` on synthetic fixtures: every node and edge kind is
      produced; the ownership guard is created only for a principal-versus-owner
      comparison or principal-filtered query; lexical edges are `lexical`; an
      unindexed language is reported, not guessed.
- [x] 3.4 Add the pinned optional extra `graph` in `pyproject.toml` (tree-sitter and
      the TypeScript/JavaScript grammar, exact versions) with lazy imports, and the
      TypeScript/JavaScript extractor (`extract_ts.py`: Express and Fastify chains,
      NestJS `@UseGuards`, TypeORM/Sequelize/Mongoose, `.query(`/`.find*(` sites).
      Tests in `tests/blue/tools/test_code_graph_ts.py`: the fixture's expected edge
      set; with the extra missing the language falls back to `lexical` and the arm
      still runs.
- [x] 3.5 Add the C# extractor (`extract_csharp.py`: `[ApiController]`, `[Route]`,
      `[Http*]`, minimal-API `Map*` with `.RequireAuthorization()`, `[Authorize]`,
      EF Core `DbContext`/`DbSet<T>`, services and repositories, dto-to-entity
      mapping). Tests in `tests/blue/tools/test_code_graph_csharp.py`: the fixture's
      expected edge set; fallback when the extra is missing.
- [x] 3.6 Add the Java extractor (`extract_java.py`: Spring `@RestController` and
      `@*Mapping`, `@Service`, `@Repository`, JPA `@Entity` and `JpaRepository<T,ID>`,
      `@PreAuthorize`/`@Secured`, `SecurityFilterChain` as a `config` node with the
      "guards unresolved" signal). Tests in
      `tests/blue/tools/test_code_graph_java.py`: the fixture's expected edge set;
      unresolved config-level security is signalled; fallback when the extra is
      missing.
- [x] 3.7 Add the PHP extractor where cheap (`extract_php.py`: Laravel `Route::*` with
      `->middleware(...)`, controllers, Eloquent models, FormRequests): tree-sitter if
      its grammar is cheap to pin, else regex only, and record the decision in design
      open question 4. Tests in `tests/blue/tools/test_code_graph_php.py`.
- [x] 3.8 Add `src/ares/blue/tools/graph_query.py` with the shared plumbing (kind
      dispatch, caps and ordering with the omitted count, confidence and `index:
      partial` marking, `[protected]` marking, path confinement, `spotlight`
      envelope, one call charged, never labelling a vulnerability) and the `find`,
      `neighbors` and `outline` kinds. Tests in
      `tests/blue/tools/test_graph_query_core.py`, `test_graph_query_find.py`,
      `test_graph_query_neighbors.py` and `test_graph_query_outline.py`: happy path
      per kind; row order and caps; `[protected]`; path escape refused; instruction-like
      node name inside the envelope; direction and depth bounds.
- [x] 3.9 Add the `routes_touching` kind (`code_graph/queries.py`). Tests in
      `tests/blue/tools/test_graph_query_routes_touching.py`: a route reaching the
      entity through service and repository; a route reaching it only through a dto
      mapped to the entity; an unrelated route not listed; the chain is shown.
- [x] 3.10 Add the `unguarded_routes` kind. Tests in
      `tests/blue/tools/test_graph_query_unguarded.py`: a guarded and an unguarded
      route to the same sink; a guard on the class, on a base class and on a global
      middleware counts; a guard of a kind not listed does not; unresolved
      config-level security is marked; the wording is structural, never a finding.
- [x] 3.11 Add the `siblings` kind with the shape definition of design §5.2. Tests
      in `tests/blue/tools/test_graph_query_siblings.py`: six update-by-id routes, five
      with an ownership check, one without: the five are listed with shared features
      and the odd one lists the missing guard as a difference; a read route is not a
      sibling of a write route; ordering is by shared features then path.
- [x] 3.12 Add `src/ares/blue/tools/repo_map.py` (design §5.3). Tests in
      `tests/blue/tools/test_repo_map.py`: only identifiers and route paths present
      in both the report and the graph; 60-line and 3 KiB caps; no code in the
      output; empty map when the report names nothing indexed.

## 4. Held-diff delivery and evaluator-side recording

- [x] 4.1 Add the limit-stop delivery in the v2 arms' shared finish (design §7):
      workspace diff as it stands, `harness_notes` line `limit_stop: <kind>`, empty
      `final_report`, no verdict, no model or tool call, no select, revert or repair.
      Tests in `tests/blue/tools/test_limit_delivery.py` with `FakeLLM`: a time-limit
      stop with a held diff; with an empty workspace; mid-phase in the sweep; no
      budget text anywhere in the captured model messages; `loop.py` hash unchanged.
- [x] 4.2 Add the evaluator-side recorder in a new module under `src/ares/eval/blue/`
      (additive, applied to every arm, no change to `RunRecord`): the per-run sidecar
      `v2_runstats.jsonl` (`model_s`, `tool_s`, `other_s`, model calls, cost under the
      pinned price, derived limit kind), the cost-ceiling watch (design §2.6) as a
      cost-metering wrapper on the model client, and the check that an arm's own
      `budget_exhausted` agrees with the derived limit. If the baseline's client
      cannot be wrapped identically without modifying its pinned module, record the
      fallback of §2.6 and the null fields, and tell the user. Tests in
      `tests/eval/blue/test_v2_runstats.py`: each limit kind is derived from usage;
      the cost ceiling ends a run as `cost`; the sidecar is written for all five
      arms on fakes; `RunRecord` schema snapshot unchanged; disagreeing flag listed.

## 5. Arms

- [x] 5.1 Add `src/ares/blue/arms/v2.py`: `ares-blue-v2` assembled from 1.2, 2.x,
      3.1, 3.8 to 3.12, 4.1 and 1.3. Tests in `tests/blue/arms/test_arm_v2.py` with
      `FakeLLM` and a fake sandbox: a scripted run that hits the guard, uses
      `read_many` and `graph_query`, and ends at a limit with the held diff
      delivered; the same task with every switch off equals the frozen
      `ares-blue-single` transcript except for the prompt.
- [x] 5.2 Add `src/ares/blue/arms/v2_sweep.py` (part 1): the Analyze phase and
      `finish_analysis`, the `sweep_query` cap, the graph tools in the right phases,
      the tolerant `finish_sweep` with auto-`unsure`, and complete refusal messages
      (design §6). Tests in `tests/blue/arms/test_v2_sweep_phases.py`: merged exit;
      fifth query refused and charged; partial and empty triage accepted; invented hit
      refused naming it; a route shown only by `siblings` is a valid target; gate
      refusal lists every problem at once.
- [x] 5.3 Add the verified `resolved_elsewhere` in `v2_sweep.py` (part 2) (design
      §6). Tests in `tests/blue/arms/test_v2_resolved_elsewhere.py`: unchanged line
      refused; changed but unrelated refused; shared service, shared guard and same
      enclosing node accepted; unindexed language and partial graph refused with the
      alternatives; free text alone never discharges a hit.
- [x] 5.4 Complete `v2_sweep.py` (part 3): merge Verify and Report (exit `submit`, at
      most one `back_to_patch`), limit-stop delivery in every phase, and wire the arm.
      Tests in `tests/blue/arms/test_arm_v2_sweep.py` with `FakeLLM`: a clean run
      completes in 4 ceremony calls; a limit during Sweep delivers the held diff.

## 6. Evaluation plumbing

- [x] 6.1 Parametrise `labs/blue/tools/real_analysis.py` (arms, primary and
      secondary contrasts with Holm over the family, strata, minimum case count,
      success definition) and add the primary held-diff success, the
      "limit-stop-as-failure" and "excl-limit-stops" views, the descriptive contrasts
      and the log-completeness check (design §10.3 items 4 to 6). Tests in
      `tests/eval/blue/test_v2_analysis.py`: run on the REAL-JR log shape with the
      REAL-JR arms and its original success definition and reproduce 3/27 versus 7/27
      and p = 0.2845 exactly (the existing brute-force tests still pass); direction
      rule; Holm over three; fewer than 12 cases is descriptive; a missing cell
      refuses to report; the design-effect contrast is printed.
- [x] 6.2 Add `labs/blue/tools/v2_summary.py`: the secondary metrics of design §9.2
      for all five arms from `RunRecord`, the traces and the sidecar: time-to-fix
      (with and without `model_s`), time to first edit, calls, repeated and useless
      calls by the one arm-agnostic definition, tokens, cost per run and per
      `strict_fix`, time split, limit kind shares. Tests in
      `tests/eval/blue/test_v2_summary.py` on synthetic records: the same repeated
      command counts the same in a baseline-shaped and a v2-shaped trace; no p-value
      is printed.
- [x] 6.3 Add the study lints and the dev launcher guards in `labs/blue/tools/v2_lint.py`
      (or `src/ares/eval/blue/lint.py`, additive): a confirmatory id must not be in
      `labs/blue/exposed_cases.yaml` nor in any dev record; a dev run must not use a
      confirmatory or held-out id; a fourth tuning round is refused; the freeze
      refuses when the run log holds a dev run `labs/blue/V2_DEV_LOG.md` does not
      list. Tests in `tests/eval/blue/test_v2_lint.py`.
- [x] 6.4 Add the run-order generator, the task-equality test and the launcher
      preconditions: the case, repetition, rotating-arm order of design §2.5; one
      `RemediationTask` and `ArmContext` per (case, repetition) identical across the
      five arms (the study budget included); the launcher refuses on a dirty worktree,
      a missing amendment ancestor, a baseline-pin mismatch, a differing config hash,
      a budget or ceilings hash not equal to the amendment's, an arm list that omits a
      frozen arm, fewer than 12 validated fresh cases, or a spend cap below the
      amendment's. The launcher script lives outside the repository as for REAL-JR;
      its checks are a tested module `labs/blue/tools/v2_preflight.py`. Tests in
      `tests/eval/blue/test_v2_preflight.py` and `test_v2_run_order.py`.
      Done: `src/ares/eval/blue/v2_order.py` (`rotated`, `run_order`, `flat_runs`: ONE function used
      by the evaluator and by the registration tooling) with an additive, default-off
      `RunConfig.rotate_arms` hook in `run.py` (cell index = case, exposure, repetition order, so a
      stop still leaves equal cells); `v2_preflight.py` (the amendment's machine-readable
      `<!-- v2-run-pin: {...} -->` block, git checks through the scope-guarded runner, baseline and
      shared-file pins against `frozen-pins.json` failing closed, config identities, study
      budget/ceilings hashes, the arm list, at least 12 fresh validated cases via `v2_lint`, the
      spend cap, `check_run_config`, `task_signature` and `check_task_equality`).

## 7. Development tuning (live; exposed cases only)

- [ ] 7.1 **(live)** Smoke-run each v2 arm once on one public exposed case with a
      tiny cap on the dev ledger; confirm the diagnostics note, the sidecar, the
      graph header and the trace look as specified, and that no budget text reaches
      the model. Needs user approval of the dev ledger and its 6.00 USD cap (design
      §11.3).
- [ ] 7.2 **(live)** Reference pass and dev round 1: the frozen `ares-blue-sweep`,
      `ares-blue` and `baseline-harness` under the new regime (81 runs, about 2 USD)
      interleaved with both v2 arms (54 runs, about 1.3 USD), on the nine REAL-JR
      `-jr` dev cases, 3 repetitions, same invocation shape as REAL-JR but with the
      study budget, from a clean worktree, in the rotating arm order. Summarise with
      `v2_summary.py`; evaluate the freeze gate (design §10.2). Fix defects only (a
      guard false positive, a graph bug), not outcomes; log every change and the
      reason in `labs/blue/V2_DEV_LOG.md` (aggregates and public cases only).
- [ ] 7.3 **(live)** Dev rounds 2 and 3 as needed (the 6.00 USD dev cap plans ONE round,
      design §11.3: a second round needs the user's decision), stopping at the gate, the third
      round or the dev cap, whichever is first. Tune only the knobs of the §3 table
      marked tunable. The frozen-arm reference of round 1 is reused. If the gate has
      not held when tuning stops, stop and report to the user (nothing is frozen).
- [ ] 7.4 **(live)** Mechanism ablation, once, after the last round: the v2 arm with
      the guard off and with the graph off, on the four exposed private dev cases, 3
      repetitions (24 runs, about 0.7 USD; it does not fit beside round 1 in the 6.00 USD cap,
      at most one variant does: design §11.3). Report which mechanism earned what. The
      only config change allowed from it is turning off a feature that demonstrably
      hurts.
- [ ] 7.5 Measure the dev per-run costs per arm from the ledger and replace the
      planning rates of design §11.1 with them; recompute the confirmatory estimate
      and cap for the actual N (design §11.2).

## 8. Freeze

- [x] 8.1 (DONE 2026-11-30: `configs/blue/v2/frozen.json` written for the round-3 pin 505a63d after the gate held on the B1+B2 corrected data, see the dev log "Freeze"; tooling done 2026-11-29: `labs/blue/tools/v2_freeze.py`
      `write|verify`, `check_frozen_file` in `v2_preflight.py`, `tests/blue/test_v2_frozen.py`;
      `labs/blue/tools/v2_gate.py` computes gate parts (a) to (e) from the run data, not from a
      flag, `tests/eval/blue/test_v2_gate.py`.)
      Only if the gate held: write `configs/blue/v2/frozen.json` (commit, sha256
      of each v2 arm config, the prompt hash, the tool-schema hashes, the budget and
      ceilings hashes) and tag nothing yet. Test in `tests/blue/test_v2_frozen.py`:
      the preflight refuses a different hash; the freeze refuses with an unlogged
      dev run.

## 9. Pre-registration

- [ ] 9.1 Wait for at least 12 fresh validated cases (task 0.4). Write
      `labs/blue/V2_PRECOMMIT.md` per design §10.3 (all twelve items), the private
      addendum **(private)** with its sha256 committed, and add a §7.8 pointer to
      `docs/EVALUATION.md`. QA and the Validator review it. It is committed BEFORE any
      confirmatory run, and the run commit descends from it. The cap values are stated
      for the actual N from the measured dev costs (design §11.2).
- [ ] 9.2 Pin the run: create a clean worktree at the amendment's descendant commit,
      record it in an "amendment run pin" section (a follow-up commit touching only
      that file), and verify with `v2_preflight.py` (no model).

## 9b. Pre-registration amendment of 2026-11-30 (three report tiers; user decisions)

- [x] 9.3 Amend the specs, design (10.6, 11.5) and `labs/blue/V2_PRECOMMIT.md`: 13 cases + XBEN pair,
      five frozen arms, 2 repetitions, three tiers in blocks, one-sided primary, 14-contrast Holm
      family, block-dropping rule, scorer pin, cost and time. `openspec validate --all` clean.
- [x] 9.4 Build the confirmatory manifests (private, outside the repository):
      `build_manifests.py` and `validate_manifests.py` in the private evaluation store. The junior and
      mid manifests build for 12 of 13 cases (one case has neither report); the expert manifest is not
      built (no tier-3 report exists yet). The `excluded` flags are copied, never lifted.
- [ ] 9.5 **(check)** Tier-1 and tier-2 supply: the one confirmatory case without a junior and a mid
      report gets them from the report agent; then the junior and mid manifests build for all 13.
- [ ] 9.6 **(check, other agent)** Tier-3 expert reports for the 13 cases are committed by the agent writing
      them (this change does not write them); record each file's sha256 in the private addendum, rebuild
      the expert manifest, run `validate_manifests.py`, and put the sha256 of the sorted per-tier hash
      lists in the pin.
- [x] 9.7 **(user / maintainer)** Authorization for the compose cases. Seven of the 13 confirmatory
      private cases and both XBEN cases are `excluded` in their manifests ("local compose target
      authorization pending maintainer approval"). The exclusion is lifted only by the maintainer's
      recorded approval (the RoE row), in a reviewed change; this change never lifts it. Until then
      the scorable set is 6 cases and the study is descriptive (below 12).
      Recorded 2026-12-01: Ibrahim Khaled (maintainer) approved the 7 compose cases and
      the XBEN pair (RoE rows added). The exclusion is
      lifted in the authorization-stage manifests and the XBEN manifest entries (approval provenance
      in each entry), NOT in the stage-1 tier manifests: those stay byte-identical to their recorded
      hashes, so stage 1 and its scorable-set digest are unchanged.
- [ ] 9.8 **(evaluator)** Pin the scorer for the confirmatory cases: the code hashes are recorded
      (`scorer-code.sha256`); the grader files and the confirmatory scoring root (faithful doubles for
      the two grader families, bad-fix controls) are pinned by hash before the pin commit.
- [ ] 9.9 **(implementer)** Extend `real_analysis.py` / `v2_summary.py` for the amended analysis
      (one-sided stratified exact test, sign test, bootstrap, the 14-contrast Holm family, tier blocks,
      reported-class `strict_fix`, tier-effect table, contaminated table, block-completeness rule), with
      tests and with the REAL-JR reproduction scenario still passing; pin its hash.
- [ ] 9.10 Pin commit (task 9.2) with `run_commit`, the manifest hashes (`manifests.sha256`), the jobs
      count, the scorer and analysis-tool hashes and the tier-report digests; run `v2_preflight.py check`.

## 9c. Staged execution (amendment of 2026-12-01; user decisions)

- [x] 9.11 Amend `V2_PRECOMMIT.md` (section 11), spec ("Staged confirmatory execution"), design 10.7: stages,
      optional-stopping rule, deferred cases, mid tier = "decent" reports, concurrency plan; fix the placeholder
      pin-block sentence the parser double-counted. `openspec validate --all` clean.
- [x] 9.12 Analysis tool: `--interim` (one repetition: counts only, cost, wall time, tamper, limit hits, every run;
      no test, no claim; the complete analysis refuses one repetition). Tests.
- [x] 9.13 Private tooling: builder maps tier 2 to the "decent" reports (one case to `report_mid.md`), junior and
      mid manifests built and hashed, launcher staged (`STAGE`, authorised cases only, J at most 2, shared ledger).
- [x] 9.14 Pin commit for stages 1 and 2 (scorer and grader pin on the junior and mid manifests, the pin block).
- [x] 9.15 **(live)** Stage 1: junior then mid, repetition 1, authorised cases, five arms. Done 2026-12-01 (60 of 60 records);
      under 11.6 this is the complete design, and the full analysis was run once on it (no claim: 6 cases). See
      `CONFIRM_RUN_PROGRESS.md` step 4.
- [~] 9.16 **(cancelled by 9.17)** Stage 2 (was pre-committed): repetition 2. Not run; the complete analysis (task 9.9)
      is run on the stage-1 data instead.
- [x] 9.17 2026-12-01, user (maintainer) decision: repetitions = 1 is the complete design; stage 2 cancelled; decided
      before any stage-1 outcome was read (only counts/infra status seen). `V2_PRECOMMIT.md` 11.6; spec "Staged
      confirmatory execution" amended; the analysis tool accepts `--repetitions 1` as the complete design only when the
      11.6 marker is present (tests); primary, Holm, sign test and bootstrap unchanged, computed on 1 repetition; the
      study stays descriptive below 12 scorable cases. New analysis digest recorded before the run (9.18).
- [x] 9.18 Record the amended `analysis_sha256` (analysis-tool commit 40e38fb) before running the complete analysis on the
      stage-1 data (tier blocks junior and mid): `V2_PRECOMMIT.md` "Pin addendum 1".

## 10. Confirmatory run (live; fresh held-out cases)

- [ ] 10.1 **(live)(private)** Run the five arms on the N confirmatory cases, 2 repetitions (amendment 9.3), in the
      four blocks of design 10.6 (junior, mid, expert, XBEN), rotation within each block, from the pinned worktree, case then repetition then arm in the
      pre-registered rotation, on the dedicated ledger and with the cap of the
      amendment. On a provider 5xx streak, an admission refusal or any abort: stop,
      keep every logged run, report, never retry silently. Needs the user's explicit
      go-ahead and `ARES_MAX_SPEND_USD` at or above the cap.
- [ ] 10.2 Analyse once with `real_analysis.py` (parametrised) and `v2_summary.py`
      exactly as pre-registered. Write the public record (aggregates only) into
      `labs/blue/V2_PROGRESS.md` and `docs/EVALUATION.md` §7.8; per-case rows stay
      private. State the claim decision by the rule of design §10.3 item 1, including
      "no claim" outcomes, the design-effect contrast at the identical budget, the
      limit-stop views and the secondary metrics.

## 11. Close

- [ ] 11.1 Archive the change (`/opsx:archive`) after 10.2: fold `blue-v2-arms`
      and `blue-v2-study` into `openspec/specs/`, confirm `openspec validate --all`
      is clean and that the frozen-pin tests still pass.
