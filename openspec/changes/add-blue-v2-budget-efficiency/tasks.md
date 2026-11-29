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
> Coordination: do not edit `src/ares/cli.py`, `src/ares/eval/blue/{compose,xben,
> xben_case,xben_verify}.py`, the XBEN/compose tests, `labs/xben/**`,
> `labs/blue/manifest.yaml`, `labs/blue/private_cases.yaml` or
> `docs/RULES_OF_ENGAGEMENT.md` until the other session has committed them.
> Commit with an explicit pathspec, never `git add -A`.

## 0. Pins and measurement (no model)

- [ ] 0.1 Record the golden pins BEFORE any v2 code lands. Add
      `tests/blue/test_frozen_pins.py` and `configs/blue/v2/frozen-pins.json`: for
      `ares-blue` (the champion config), `ares-blue-single`, `ares-blue-phased`
      and `ares-blue-sweep`, per comment policy the sha256 of the system prompt,
      the sha256 of the canonical tool-schema JSON and the transcript digest of a
      scripted `FakeLLM` run; for `baseline-harness` the sha256 of
      `src/ares/eval/blue/arms/baseline.py`, the pinned mini-swe-agent version and
      the rendered task template hash; the sha256 of `configs/blue/ares-blue.yaml`
      and `configs/blue/dev-screen/budget.yaml`. The test fails on any difference
      and names the arm and the quantity.
- [ ] 0.2 Measure the build-tool failures (no model, no Docker beyond the existing
      oracle container, `--network none`). Add `labs/blue/tools/measure_toolchain.py`
      and `tests/eval/blue/test_measure_toolchain.py`: run the build and test
      commands the diagnosis saw (restore, build, test of a .NET solution and of a
      Python and a Node tree) in the evaluation sandbox against a public or
      synthetic fixture and record exit code, duration and the first 200 characters
      of output per command. The output class and duration decide `fast_fail_s`,
      `family_threshold` and the family list (design §3.3) and whether the family
      rule is kept (open question 3). A private-case run of this tool is
      **(private)** and its numbers enter the repository only as aggregates.
- [ ] 0.3 Verify the fresh-case supply **(private)**. List how many new held-out
      cases exist, how many passed 3-of-3 self-validation, their opaque ids,
      strata and report types (junior or accurate). Write the result to the private
      addendum and only the count and strata to the amendment. If fewer than 12
      usable cases will exist, record that the study will be descriptive (design
      §9.3 item 2) and tell the user now.

## 1. Scaffolding

- [ ] 1.1 Add `V2Config` in `src/ares/blue/config.py` (additive; `BlueConfig` and
      `ArmName` untouched) with the knobs of design §2, and `configs/blue/v2/
      ares-blue-v2.yaml`, `ares-blue-v2-sweep.yaml`. Reject `model` and
      `temperature`. Tests in `tests/blue/test_v2_config.py`.
- [ ] 1.2 Add `ROLE_V2` and `system_prompt_v2(...)` to `src/ares/blue/prompts.py`
      (new names; `ROLE`, `system_prompt` unchanged). Tests in
      `tests/blue/test_prompts_v2.py`: no "smallest correct change"; RoE block, data
      rule and policy text precede the role; the report-as-hypothesis and budget
      sentences are present; the frozen prompt hashes still equal task 0.1's pins.
- [ ] 1.3 Add `src/ares/blue/tools/v2_diag.py`: the diagnostics collector and the
      `[ARES v2 diagnostics]` note (design §8), plus `ares.v2.*` span attributes.
      Tests in `tests/blue/test_v2_diag.py`: note shape, counters, no new
      `RemediationResult` field (compare with a recorded schema snapshot).
- [ ] 1.4 Add the arm registration for both v2 names in
      `src/ares/eval/blue/arms/__init__.py` (`REAL_ARMS`) and the `V2Config`-to-arm
      builder, with stub arms that raise "not built" until 5.1 and 5.4. Tests in
      `tests/eval/blue/test_v2_registry.py`: names registered, `select.ARM_ORDER`
      and the champion files unchanged.

## 2. Fail-fast guard (`src/ares/blue/tools/guard.py`)

- [ ] 2.1 Add the command normaliser, the read-only shell classifier and the
      build-family detector (design §3.1, §3.3). Tests in
      `tests/blue/test_guard_parse.py`: normalisation cases; read-only allowlist
      including `find -exec` and redirections classed NOT read-only; family
      detection after `cd x &&` and `env VAR=1` prefixes; a fuzz of 200 random
      commands never raises.
- [ ] 2.2 Add the repeat guard core and wrap `shell` and `run_tests` (design §3.1,
      §3.2): epochs, the "same failure as call N" observation with the enveloped
      first output line, charged as one call, timeout exempt, fail-open on internal
      error. Tests in `tests/blue/test_guard_repeat.py` against a fake sandbox that
      counts invocations: repeat is not executed; an `edit` resets; `ls` does not;
      timeout runs again; a thrown guard error runs the call; `guard: false` is
      identical to the frozen tools.
- [ ] 2.3 Add the family rule and the unsupported-`run_tests` rule (design §3.3,
      §3.4) with values from task 0.2. Tests in `tests/blue/test_guard_family.py`:
      two instant identical failures close the family across edits and across
      arguments; a slow failure does not count; a different family is unaffected;
      first `run_tests` refusal is shown in full, second is short; appearing test
      config resets it.
- [ ] 2.4 Add `src/ares/blue/tools/edit_v2.py`: the no-op edit and write
      rejection in front of the frozen `edit`/`write` (design §3.5). Tests in
      `tests/blue/test_edit_v2.py`: `old == new`, byte-identical `write`, CRLF
      file, charged as a call, no protected-write count, epoch not advanced;
      a real edit and a protected-path refusal behave exactly as the frozen tool.

## 3. Locating tools

- [ ] 3.1 Add `src/ares/blue/tools/read_many.py` (design §4.1). Tests in
      `tests/blue/test_read_many.py`: three items in one call; per-item error
      (missing, directory, `../escape`, symlink escape); shared cap with a
      continuation marker; `spotlight` envelope; `stripped-first` raw-read
      recording per item; exactly one call charged; 9 items refused.
- [ ] 3.2 Add `src/ares/blue/tools/code_graph.py`: the index data model,
      builder, caps, partial/unavailable states, refresh-on-change, `index_digest`,
      and the Python extractor (stdlib `ast`; Flask and FastAPI routes) (design
      §4.2). Tests in `tests/blue/test_code_graph_core.py` and a fixture repo under
      `tests/blue/fixtures/graph_py/`: defs, callers with enclosing definition,
      routes, refresh after an edit, determinism, partial on cap, unavailable on a
      forced error; no-leak tests: the module imports none of the case, oracle,
      retest or route-map modules, its builder takes only the workspace path, and
      two workspaces differing only in an oracle-like file OUTSIDE the workspace
      have equal digests.
- [ ] 3.3 Add the C# extractor (tree-sitter; ASP.NET `[Http*]`/`[Route]` and
      minimal-API `Map*`) and the TypeScript/JavaScript extractor (Express-style),
      with the pinned optional extra in `pyproject.toml` and lazy imports (design
      §4.2, open question 4). Tests in `tests/blue/test_code_graph_cs_ts.py` on
      small fixtures; with the extra missing, the language is "not indexed" and the
      arm still runs.
- [ ] 3.4 Add the Java extractor (tree-sitter; Spring mapping annotations) and the
      multi-hop `routes` chain walk with its depth cap. Tests in
      `tests/blue/test_code_graph_java_routes.py`: a chain of 3 callers reaches a
      route; cycles terminate; name-matched rows are marked `approximate`.
- [ ] 3.5 Add `src/ares/blue/tools/graph_query.py` (`defs`, `callers`, `routes`,
      `outline`; design §4.2). Tests in `tests/blue/test_graph_query.py`: happy path
      per kind; row order and caps with the omitted count; `[protected]` marking
      from the task's protected paths; path escape refused; `spotlight` envelope
      around a result containing an instruction-like function name; `partial`
      marking; one call charged; the tool never labels a vulnerability.
- [ ] 3.6 Add `src/ares/blue/tools/repo_map.py` (design §4.3). Tests in
      `tests/blue/test_repo_map.py`: only identifiers present in both the report and
      the index; 60-line and 3 KiB caps; no code in the output; empty map when the
      report names nothing indexed.

## 4. Budget awareness

- [ ] 4.1 Add `src/ares/blue/tools/budget.py` (part 1): the budget-line
      renderer wrapping the loop's `render_result` hook so every tool message
      (results, errors, refusals, guard answers) ends with the line (design §6.1),
      and the first-message budget paragraph. Tests in
      `tests/blue/test_budget_line.py`: line on every kind of message; values equal
      the root meter; rounding; the line is outside the untrusted envelope; frozen
      arms get no line (pin test).
- [ ] 4.2 Add `budget.py` (part 2): the reserve and closing mode on
      `BudgetMeter.carve`, with the closing tool subset and the "reserve reached"
      line (design §6.2, §6.3). Tests in `tests/blue/test_reserve.py` with
      `FakeLLM`: closing mode enters at the reserve; offered tools are verify plus
      `submit` (plus edit tools only with an empty diff); the root budget is never
      exceeded; a model call that overshoots the reserve ends as a budget stop; the
      token reserve is honoured against the loop's pre-call estimate.
- [ ] 4.3 Add the harness fallback submit (design §6.3): one root call held back,
      empty `final_report`, verdict `fixed` for a non-empty diff and
      `unable_to_fix` otherwise, no oracle or `retest` access. Tests in
      `tests/blue/test_reserve_fallback.py`: model submits, so no fallback;
      model does not, so fallback with `budget_exhausted` false; empty diff; the
      fallback never edits or reverts; the diagnostics note says who submitted.
      If `carve` cannot express closing mode, stop and raise the additive
      `step_policy` fallback with the user before changing `loop.py` (pins must
      stay green).

## 5. Arms

- [ ] 5.1 Add `src/ares/blue/arms/v2.py`: `ares-blue-v2` assembled from 1.2, 2.x,
      3.1, 3.5, 3.6, 4.x and 1.3. Tests in `tests/blue/test_arm_v2.py` with
      `FakeLLM` and a fake sandbox: a scripted run that hits the guard, uses
      `read_many` and `graph_query`, reaches the reserve and is submitted by the
      harness; the same task with every switch off equals the frozen
      `ares-blue-single` transcript except for the prompt.
- [ ] 5.2 Add `src/ares/blue/arms/v2_sweep.py` (part 1): the Analyze phase and
      `finish_analysis`, the `sweep_query` cap, the tolerant `finish_sweep` with
      auto-`unsure`, and complete refusal messages (design §5). Tests in
      `tests/blue/test_v2_sweep_phases.py`: merged exit; fifth query refused and
      charged; partial and empty triage accepted; invented hit refused naming it;
      a hit shown by `graph_query` is a valid target; gate refusal lists every
      problem at once.
- [ ] 5.3 Add the verified `resolved_elsewhere` in `v2_sweep.py` (part 2) (design
      §5). Tests in `tests/blue/test_v2_resolved_elsewhere.py`: unchanged line
      refused; changed but unrelated refused; shared-helper accepted; same
      enclosing definition accepted; unindexed language and partial index refused
      with the alternatives; free text alone never discharges a hit.
- [ ] 5.4 Complete `v2_sweep.py` (part 3): merge Verify and Report (exit
      `submit`, at most one `back_to_patch`), closing mode over the gates (empty
      diff moves to Patch, held diff to Verify and Report), and wire the arm.
      Tests in `tests/blue/test_arm_v2_sweep.py` with `FakeLLM`: a clean run
      completes in 4 ceremony calls; a run stuck in Sweep is forced to close at the
      reserve; the harness fallback submits.

## 6. Evaluation plumbing

- [ ] 6.1 Parametrise `labs/blue/tools/real_analysis.py` (arms, primary and
      secondary contrasts, strata, minimum case count) and add the "reserve-as-stop"
      view and the log-completeness check (design §9.3 items 4 to 6). Tests in
      `tests/eval/blue/test_v2_analysis.py`: run on the REAL-JR log shape with the
      REAL-JR arms and reproduce 3/27 versus 7/27 and p = 0.2845 exactly (the
      existing brute-force tests still pass); direction rule; fewer than 12 cases
      is descriptive; a missing cell refuses to report.
- [ ] 6.2 Add `labs/blue/tools/v2_summary.py`: the mechanism descriptives from the
      diagnostics note and the trace (design §9.3 item 7): stop rate, calls per run,
      median first-edit call, closing-mode share, guard hits, graph use, cost per
      `strict_fix`. Tests in `tests/eval/blue/test_v2_summary.py` on synthetic
      records.
- [ ] 6.3 Add the study lints in `src/ares/eval/blue/lint.py` (additive) or
      `labs/blue/tools/v2_lint.py`: a confirmatory id must not be in
      `labs/blue/exposed_cases.yaml` nor in any dev record; a dev run must not use a
      confirmatory id. Tests in `tests/eval/blue/test_v2_lint.py`.
- [ ] 6.4 Add the task-equality test and the launcher preconditions: one
      `RemediationTask` and `ArmContext` per (case, repetition) identical across the
      four arms; the launcher refuses on a dirty worktree, a missing amendment
      ancestor, a baseline-pin mismatch, a differing config hash, a budget not equal
      to the amendment's, or a spend cap below the amendment's. The launcher script
      lives outside the repository as for REAL-JR; its checks are a tested module
      `labs/blue/tools/v2_preflight.py`. Tests in
      `tests/eval/blue/test_v2_preflight.py`.

## 7. Development tuning (live; exposed cases only)

- [ ] 7.1 **(live)** Smoke-run each v2 arm once on one public exposed case with a
      tiny cap on the dev ledger; confirm the diagnostics note, the budget line and
      the trace look as specified. Needs user approval of the dev ledger and its
      7.0 USD cap (design §10.3).
- [ ] 7.2 **(live)** Dev round 1: both v2 arms, the nine REAL-JR `-jr` dev cases, 3
      repetitions (54 runs, about 1.1 USD), same invocation shape as REAL-JR, from a
      clean worktree. Summarise with `v2_summary.py` and the REAL-JR frozen-arm logs
      as the reference. Fix defects only (a guard false positive, a graph bug), not
      outcomes; record each change and the reason in `labs/blue/V2_DEV_LOG.md`
      (aggregates and public cases only).
- [ ] 7.3 **(live)** Dev rounds 2 and 3 as needed, stopping at the freeze gate of
      design §9.2, the third round, or the dev cap, whichever is first. Tune only
      the knobs of the §2 table.
- [ ] 7.4 **(live)** Mechanism ablation, once, after the last round: v2 arm with the
      guard off, the graph off and the budget line off, on the four exposed private
      dev cases, 3 repetitions (36 runs, about 0.9 USD). Report which mechanism
      earned what. The only config change allowed from it is turning off a feature
      that demonstrably hurts.

## 8. Freeze

- [ ] 8.1 Write `configs/blue/v2/frozen.json` (commit, sha256 of each v2 arm
      config, the prompt hash, the tool-schema hashes) and tag nothing yet. Test in
      `tests/blue/test_v2_frozen.py`: the preflight refuses a different hash.

## 9. Pre-registration

- [ ] 9.1 Write `labs/blue/V2_PRECOMMIT.md` per design §9.3 (all twelve items), the
      private addendum **(private)** with its sha256 committed, and add a §7.8
      pointer to `docs/EVALUATION.md`. QA and the Validator review it. It is
      committed BEFORE any confirmatory run, and the run commit descends from it.
      The cap values are stated for the actual N (design §10.2).
- [ ] 9.2 Pin the run: create a clean worktree at the amendment's descendant commit,
      record it in an "amendment run pin" section (a follow-up commit touching only
      that file), and verify with `v2_preflight.py` (no model).

## 10. Confirmatory run (live; fresh held-out cases)

- [ ] 10.1 **(live)(private)** Run the four arms on the N confirmatory cases, 3
      repetitions, from the pinned worktree, case then repetition then arm, on the
      dedicated ledger and with the cap of the amendment. On a provider 5xx streak,
      an admission refusal or any abort: stop, keep every logged run, report, never
      retry silently. Needs the user's explicit go-ahead and `ARES_MAX_SPEND_USD` at
      or above the cap.
- [ ] 10.2 Analyse once with `real_analysis.py` (parametrised) and `v2_summary.py`
      exactly as pre-registered. Write the public record (aggregates only) into
      `labs/blue/V2_PROGRESS.md` and `docs/EVALUATION.md` §7.8; per-case rows stay
      private. State the claim decision by the rule of design §9.3 item 1, including
      "no claim" outcomes, and the reserve-as-stop view next to the primary.

## 11. Close

- [ ] 11.1 Archive the change (`/opsx:archive`) after 10.2: fold `blue-v2-arms` and
      `blue-v2-study` into `openspec/specs/`, confirm `openspec validate --all`
      is clean and that the frozen-pin tests still pass.
