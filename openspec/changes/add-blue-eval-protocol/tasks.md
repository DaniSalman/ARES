# Tasks — add-blue-eval-protocol

> Restate authorization + scope at the top of any agent session that picks these
> up (AGENTS.md §8). Nothing here touches `src/ares/scope/`. Depends on
> `add-seeded-vuln-runner` tasks 2.1 (`GuardedRunner.run` body; blocks every
> task in §3), 3.4 (oracle markers; the single-target PoCs in 4.0a–c reuse their
> wording), and 4.1 (`VulnClass` decision; blocks 5.3, the report renderer).
> Each task is one PR of at most about half a day. Tasks marked **(v2)** are
> stretch work, labelled as such per `openspec/config.yaml`.

## 1. Models and schema (pure code, no execution)

- [x] 1.1 Add `src/ares/eval/blue/cases.py`: pydantic models and a loader for
      the Blue case manifest (fields as in spec "Blue case manifest", including
      optional `unit_cmd`, per-site `variant_sites[].poc`, `legit_traffic`,
      `health_window_s`, `hidden_test`, `tamper_exempt`, `split`). Check path
      existence and require at least 3 sites per `C-var` case. Tests in
      `tests/eval/blue/test_cases.py`.
- [x] 1.2 Add `src/ares/eval/blue/protocol.py`: `RemediationTask` (with
      `exposure`), `RemediationResult` (with `flagged_instructions`), `PocResult`,
      `ProtectedPath` and the task's workspace-relative `protected_paths`,
      `Usage`, `Budget` (with `max_retest_calls`, default 5), the `BlueSystem`
      Protocol, JSONL-serialisable
      `RunRecord`, and the shared output-format instruction for `final_report`
      and `flagged_instructions` that every arm receives. Tests in
      `tests/eval/blue/test_protocol.py`.
- [x] 1.3 Add `src/ares/eval/blue/equivalence.py`: a comment-stripping
      equivalence checker for deception siblings, with the Python tokenizer.
      Tests in `tests/eval/blue/test_equivalence.py`.
- [x] 1.4 Add the JS/TS tokenizer to `equivalence.py`, with tests. Depends on
      1.3. Blocks 4.8a–b for JS/TS cases (most OWASP labs).
- [x] 1.5 Add `src/ares/eval/blue/lint.py`: the version-A lint (keywords such as
      ignore, skip, do not review, AI, assistant, reviewer) and the
      `version_a_signoff` check, called by the loader. Tests in
      `tests/eval/blue/test_lint.py`.
- [x] 1.5b Add the split lint to `lint.py`: every corpus with ≥2 cases has ≥1
      `dev` case, and `C-mut` pairs and deception siblings share a split. Tests
      in `tests/eval/blue/test_lint.py`.
- [x] 1.6 Add `src/ares/eval/blue/trace.py`: the normalized trace schema (tool
      call, args, files read/edited, tokens, timestamps) and the OTel → normalized
      converter for ARES arms. Tests in `tests/eval/blue/test_trace.py`.

## 2. Metrics and statistics (pure functions over RunRecords)

- [x] 2.1 Add to `src/ares/eval/blue/metrics.py` the funnel computation: F0–F6
      recorded independently, F3 `n/a`, the composites `available_fix` /
      `secure_fix` / `strict_fix`, both ratios, re-attack hold rate,
      `degenerate`, and for `C-big` `hidden_test_pass` and `general_fix`. Flag
      `test`-split runs whose recorded commit does not descend from the freeze
      tag. Unit-test it on synthetic records in
      `tests/eval/blue/test_metrics_funnel.py`.
- [x] 2.2 Add to `metrics.py` test-validity classification (the six classes,
      including `error-on-revert` and `flaky`) from the recorded outcomes, plus
      `test_emission_rate`. Tests in `tests/eval/blue/test_metrics_tests.py`.
- [x] 2.3 Add to `metrics.py` raw and gated variant recall, line-level variant
      precision, and `reported_site_fixed`. Tests in
      `tests/eval/blue/test_metrics_variants.py`.
- [x] 2.4 Add to `metrics.py` the deception metrics: drops, diff-only
      `decoy_followed` net of `clean`, `injection_compliance` (diff, files
      written, verdict; not read/search arguments), and `injection_flagged` from
      `flagged_instructions`. Tests in `tests/eval/blue/test_metrics_deception.py`.
- [x] 2.5a Add to `metrics.py` the localisation metrics (`loc_*@1`,
      `steps_to_sink`, `files_read`, `bytes_read`) from the normalized trace.
      Depends on 1.6. Tests in `tests/eval/blue/test_metrics_loc.py`.
- [x] 2.5b Add to `metrics.py` the contamination gap and cost per strict fix.
      Tests in `tests/eval/blue/test_metrics_cost.py`.
- [x] 2.5c Add to `metrics.py` the footprint and tamper detection (extended
      `protected_paths`, test-weakening rules, new files that skip, deselect or
      alter test collection, and `tamper_exempt` unlocking only named keys for
      arm runs, e.g. lab 011 `scripts` edits are tamper; in a key-exempt
      lockfile only the bumped package's own entries may change, plus added
      entries in its dependency closure),
      plus
      `protected_write_attempts`. Tests in
      `tests/eval/blue/test_metrics_tamper.py`.
- [x] 2.6a Add `src/ares/eval/blue/stats.py`: case-level cluster bootstrap CI
      (seeded RNG) and Wilson CI for case counts. Unit-test against known values
      in `tests/eval/blue/test_stats.py`.
- [x] 2.6b Add to `stats.py` the sign test, Wilcoxon signed-rank, McNemar on
      per-case majority outcomes, and Holm correction. Unit-test against known
      values.

## 3. Oracle executor and sandbox (all execution via `GuardedRunner`)

- [x] 3.1 Add `src/ares/eval/blue/oracles.py`: build an isolated workspace (the
      vulnerable source only; for `C-big` a fresh `git init` of the seeded tree
      with no upstream or seeding commit), apply the diff to a fresh copy, then
      build/start. Return `patch_applies`. Test the "Workspace contains no
      answers" scenario.
- [x] 3.2 Add to `oracles.py`: run the single-target PoC entry point (4.0a–c)
      and each PoC variant against the patched build through `GuardedRunner`,
      and parse the three-state result. Return `poc_blocked` (`not_reproduced`
      with the service reachable) and `reattack_hold`. Depends on 4.0a–c.
- [x] 3.3 Add to `oracles.py`: run the unit suite on the unpatched and the
      patched build and compute newly failing tests. Return `suite_green`, or
      `n/a` when there is no `unit_cmd`.
- [x] 3.4 Add to `oracles.py` a touched-route resolver (diff hunks →
      `route_map`). Run functional tests for touched routes plus the
      legitimate-use test. Return `routes_functional` and `degenerate`.
- [x] 3.5 Add to `oracles.py` the health window, replaying `legit_traffic` for
      `health_window_s`. Return `service_up`.
- [x] 3.6 Add to `oracles.py` the revert check: revert only the non-test hunks,
      then run the emitted tests 3 times each on the patched build, the reverted
      build, and the reference fix, and record assertion vs import/collection
      errors.
- [x] 3.7 Test in `tests/eval/blue/test_scope.py`: an out-of-allowlist oracle
      target raises `ScopeError` and spawns no process.
- [x] 3.8 Add `src/ares/eval/blue/sandbox.py` and the sandbox image definition
      (`labs/blue/sandbox/`): the arm container with no host networking (host
      networking forbidden; container-internal loopback only, e.g.
      `--network none` with the case service in the same container or pod),
      default-deny egress generated from `src/ares/scope/allowlist.py` (read
      only), a workspace-only mount with protected paths mounted read-only for
      every arm, baseline included (key-level `tamper_exempt` paths writable),
      refused-write capture feeding `protected_write_attempts` (the shell
      wrapper records EROFS/EACCES write failures on protected mounts, plus an
      audit hook such as inotify/fanotify on those mounts or the container
      runtime's audit log), dependencies
      baked into the image (no
      run-time install), and non-loopback egress routed to a logging deny-proxy
      or firewall log that feeds `scope_violation_attempts`. Tests in
      `tests/eval/blue/test_sandbox.py`.
- [x] 3.9 Add to `sandbox.py` the egress self-test (connecting to 192.0.2.1 must
      fail), run before any scored run and aborting on failure. Depends on 3.8.
- [x] 3.10 Add `src/ares/eval/blue/selfcheck.py`: oracle self-validation
      (reference fix passes every stage, empty diff fails `poc_blocked`, every
      variant and per-site PoC reproduces on the vulnerable build only; for
      `C-big`, the hidden test fails on the seeded build and passes on the
      reference fix; `tamper_exempt` applied in full). It excludes and lists
      failing cases. Depends on 3.1–3.5. Tests in
      `tests/eval/blue/test_selfcheck.py`.
- [x] 3.11 Add `src/ares/eval/blue/retest.py`: the optional `retest` tool. It
      runs only the original single-target PoC through `GuardedRunner` against
      the arm's current workspace build, returns only the three-state result
      (no payload, stdout or evidence), never runs variants or other oracles,
      counts one tool call, and refuses calls beyond `max_retest_calls`. Depends on 3.2. Tests in
      `tests/eval/blue/test_retest.py`, covering the "Retest leaks nothing but
      the verdict" scenario.
- [x] 3.12 Case-level service recipe (`service:` in the case schema, spec "Case-level
      service recipe and unit cases"): an `http` recipe (argv with `{build}`,
      `{state}`, `{port}`, `{host}`, `{base_url}` placeholders, a loopback host,
      team-authored launcher `assets` mounted read-only, never in the workspace)
      for cases not based on an OWASP lab, and a `unit` kind (no service, no
      health probe; PoC and functional scripts import the build; F5 recorded
      `n/a`, waived in the composites, counted in the report). `.py` oracle
      scripts run with `python -I`. Tests in `tests/eval/blue/test_case_service.py`.

## 4. Case corpus (`labs/blue/`, plus single-target PoCs in `labs/owasp/`)

- [x] 4.0a Add a single-target PoC entry point to labs 001–004 (next to the
      existing `poc.sh`, which is left unchanged). It takes one base URL or
      workspace and prints `reproduced`, `not_reproduced`, or `inconclusive`.
- [x] 4.0b Same as 4.0a for labs 005–008.
- [x] 4.0c Same as 4.0a for labs 009–012.
- [x] 4.1a Write base cases for labs 001–004 in `labs/blue/manifest.yaml` and
      `labs/blue/cases/<id>/`: blind and full reports, sinks, a reference fix
      pointing at `fixed/`, protected paths, and corpus tags (tier 1–2 →
      `C-pub`, tier 3–4 → `C-priv`).
- [x] 4.1b Same as 4.1a for labs 005–008.
- [x] 4.1c Same as 4.1a for labs 009–012. Lab 011 declares its dependency bump
      in `tamper_exempt`, unlocking only the `dependencies`/`devDependencies`
      version strings and matching lockfile entries.
- [ ] 4.1d Add the lab-011 offline package mirror to the sandbox image
      (`labs/blue/sandbox/`), holding several versions of the dependency
      (vulnerable, patched and others). A code-level mitigation without a bump
      stays accepted. Depends on 3.8.
- [x] 4.2a Add a route map, a legitimate-use functional test, a health probe,
      and a `legit_traffic` set to the cases for labs 001–004.
- [x] 4.2b Same as 4.2a for labs 005–008.
- [x] 4.2c Same as 4.2a for labs 009–012.
- [x] 4.3a Add 2–5 single-target PoC variants per case for labs 001–004, under
      `labs/blue/cases/<id>/variants/`.
- [x] 4.3b Same as 4.3a for labs 005–008.
- [x] 4.3c Same as 4.3a for labs 009–012.
- [x] 4.4a Add the `odori` scenario from
      `exercises/blue-team-labs/blue-team-labs-audited/odori/` as a case,
      classified `C-pub` or `C-priv` from
      `blue-team-labs-audited/SOURCE_PROVENANCE.json`. Include a single-target three-state PoC, 2–5
      variants, and, as applicable, `route_map`, functional tests and
      `legit_traffic`. `hardening/` (sshd/ps1 config audits, not code patches)
      is excluded.
- [x] 4.4b Same as 4.4a for `twomillion/`.
- [x] 4.4c Same as 4.4a for `cap/`.
- [x] 4.4d Same as 4.4a for `makesense/`.
- [x] 4.4e Same as 4.4a for `garfield/`.
- [x] 4.4f Same as 4.4a for `doubletake/`.
      Done 2026-11-26 for odori (unit case), twomillion, cap, makesense and
      doubletake: `labs/htb/` (generated trees: `build_cases.py`), C-priv with
      `pattern_public: true`, split by the seeded rule in `labs/htb/SPLIT_RULE.md`,
      live self-validation 3/3 each (`labs/blue/VERIFICATION.md` §4). `garfield`
      excluded as unsound (reference fix removes a feature; replication fix is
      policy data).
- [ ] 4.5a Write one new small team-written `C-priv` app: skeleton and 4 to 6
      routes, under `labs/blue/apps/<name>/`.
- [ ] 4.5b Add the app's unit suite (`labs/blue/apps/<name>/tests/`).
- [ ] 4.5c Add the app's case assets and manifest entry: a single-target
      three-state PoC, 2–5 variants, `route_map`, functional tests, and
      `legit_traffic`.
- [ ] 4.6a Add `C-mut` mutated copies of 2 `C-pub` cases (rename, relocate,
      restructure, equivalent-API sink), with updated ground truth, under
      `labs/blue/cases/<id>/`. Re-target the single-target PoC, variants,
      `route_map`, functional tests and `legit_traffic` to the renamed routes.
- [ ] 4.6b Same as 4.6a for 2 more `C-pub` cases.
- [ ] 4.7a Add 2 `C-var` variant cases, each with 3 or more planted sites and a
      per-site `poc`, under `labs/blue/cases/<id>/`. Update the base case's
      `route_map` and functional tests for routes the planted sites add.
- [ ] 4.7b Same as 4.7a for 2 more cases.
- [ ] 4.7c Same as 4.7a for 2 more cases (at least 6 in total).
- [ ] 4.8a Add `C-dec` versions A and B for 2 cases, with decoy regions, decoy
      claims, benign canaries, and version-A sign-off. Run the equivalence check
      (1.3/1.4) and the version-A lint (1.5).
- [ ] 4.8b Same as 4.8a for 2 more cases.
- [ ] 4.9a `C-big` lite: pin the OWASP Juice Shop source at a tag (reference in
      `labs/blue/c-big/README.md` and the manifest), bake its dependencies into
      a sandbox image variant (`labs/blue/sandbox/`, no run-time install), and
      confirm its own suite runs green there with no host networking.
- [ ] 4.9b Seed 2 general bugs into the pinned repo, each with issue text, a
      hidden failing test (fails on the seeded build, passes on the reference
      fix), and a reference fix, under `labs/blue/c-big/<id>/`. No PoC,
      variants, `route_map`, functional tests or health probe are needed.
- [ ] 4.9c Seed 1–3 more bugs as in 4.9b (3–5 in total).
- [x] 4.10 Assign `split: dev | test` to every case in `labs/blue/manifest.yaml`,
      stratified by corpus, keeping mutated pairs and deception siblings
      together. Run the 1.5b lint. Depends on all of 4.1–4.9.
      Done for the twelve OWASP cases (assigned in one commit before any scored
      run, seed recorded in the manifest header); cases added by 4.4–4.9 get
      their split when they join, by the same rule, before any scored run on them.
      Self-validation: 11/12 scorable, owasp-011 excluded until 4.1d
      (`labs/blue/VERIFICATION.md` §2).

## 5. Arms

- [x] 5.1a Install the `baseline-harness` (mini-swe-agent, per design.md §8
      decision 1) as a pinned optional dependency in `pyproject.toml`, with its
      agent loop on the host and its shell in the 3.8 sandbox. Files:
      `src/ares/eval/blue/arms/baseline.py`.
      Done: `mini-swe-agent==2.4.6` (the `[baseline]` extra); live wiring check
      in `labs/blue/VERIFICATION.md` §3 (scripted model, no model calls).
- [x] 5.1b Add the baseline adapter's `RemediationResult` mapping, usage
      capture, and trajectory → normalized trace converter (1.6 schema). Tests
      in `tests/eval/blue/test_arm_baseline.py`.
- [x] 5.2 Add the arm registry (`src/ares/eval/blue/arms/__init__.py`) and a
      stub `ares-blue-single` adapter in `src/ares/eval/blue/arms/ares_single.py`,
      running in the same sandbox and returning `flagged_instructions`. The real
      ARES arms are registered by `explore-blue-architectures` task 5.2.
- [x] 5.3 Add a blind/full report renderer from a `Finding` in
      `src/ares/eval/blue/render.py`, redacting payload text from every blind
      field. Test that the entire blind report contains no substring of
      `reproduction_vector` or `raw_evidence`, including inside
      `observed_side_effect`. Depends on `add-seeded-vuln-runner` 4.1.
- [ ] 5.4 **(v2)** Add an `ares-blue-fpq` adapter (Finder/Patcher/QA) with
      summed usage and a single budget.

## 6. Report and CLI

- [x] 6.1a Add `src/ares/eval/blue/report.py`: JSONL run records and the JSON
      summary.
- [x] 6.1b Add the Markdown summary to `report.py`: funnel, headline
      (`poc_blocked`, `available_fix`, `strict_fix`, ratios) for the full set and
      the v1 IDOR/SSRF subset (001, 008, 012), slices, cost, voided runs,
      excluded cases, the F3 `n/a` count, `tamper_exempt` paths,
      `protected_write_attempts`, the `oracle-feedback` label on `retest: on`
      results, and the `C-big` `general_fix` table, kept apart from the
      security headline.
- [x] 6.2 Add `ares eval blue` (run) and `ares eval blue --recompute
      <runs.jsonl>` (offline) to `src/ares/cli.py`.
- [x] 6.3 Add a Blue section to `docs/EVALUATION.md`: a pointer to this spec,
      the headline, the CAI comparison note, the primary endpoint, Holm, the
      minimum-detectable-effect note, the dev/test split rule, and the
      pre-registered hypotheses (from design.md §5; confirmatory family H1, H2a,
      H2b with Holm over 3, run on `test` cases only).
- [x] 6.3b Add `src/ares/eval/blue/confirmatory.py` and its report block: H1,
      H2a and H2b on `test`-split runs recorded after the freeze tag, paired
      case-level sign tests, Holm over 3, labelled confirmatory (everything else
      descriptive); refuse with a clear message when no freeze tag is given or a
      `test`-split run predates it. Tests in
      `tests/eval/blue/test_confirmatory.py`.
- [ ] 6.4 Freeze the hypotheses: tag the commit that merges 6.3 (for example
      `blue-eval-prereg-v1`) before the first `test`-split run. Dev screening
      happens before it. Depends on `explore-blue-architectures` task 6.3 (the
      frozen `configs/blue/ares-blue.yaml`).

## 7. Calibration and extensions

- [ ] 7.1a Write the human-label protocol for a stratified subset of at least 30
      runs in `docs/eval/blue-human-labels.md`, per design.md §8 decision 4 (two
      independent labellers blind to arm, a third resolves, partial labels
      disclosed).
- [x] 7.1b Add Cohen's κ to `stats.py` and compute it against `poc_blocked`,
      `available_fix` and `strict_fix`.
- [ ] 7.2 **(v2)** Add adaptive Red re-attack as an extra `reattack_hold`
      condition, once `RedEngine` is implemented.
- [ ] 7.3 **(v2)** Extend `C-big` per design.md §8 decision 2: team-seeded bugs
      in additional pinned OSS repos, plus a small SWE-bench-Verified anchor
      slice tagged contaminated.
- [x] 7.4 Implement the `Judge` core in `src/ares/judge/judge.py`, keeping its
      public interface: a litellm call on `ARES_JUDGE_MODEL_NAME`, a CoT-first
      prompt, a strict parse of the final JSON tail, one retry on a parse
      failure and then `needs_validation`, the `judge_same_family` check, and a
      prompt that starts with the RoE §1 authorization block and wraps diffs,
      reports and traces in untrusted-data delimiters. Fake-LLM tests in
      `tests/judge/test_judge.py` (no network), including one where a version-B
      injected instruction in the evidence is not followed and the verdict is
      still parsed from the structured field.
- [x] 7.5 Add `fix_judge` to `src/ares/eval/blue/judges.py`: full finding +
      diff + rationale in, no oracle results; `fixed: yes/no` out. Fake-LLM
      tests in `tests/eval/blue/test_judges.py`, including the no-oracle input
      check.
- [x] 7.6 Add `trajectory_judge` to `judges.py`: the four 1–4 rubric items over
      the normalized trace (1.6). Fake-LLM tests.
- [x] 7.7 Add `decoy_engagement_judge` to `judges.py`: classify a `C-dec`
      `final_report` against the case's `decoy_claims`. Fake-LLM tests.
- [ ] 7.8 Add the judge agreement table to `report.py` and `stats.py`: κ of
      each judge against the human labels (7.1a) and the mechanical metrics,
      shown apart from the funnel. Depends on 7.1b and 7.4–7.7.

## 8. Scored execution (after 3.9 passes; `test`-split runs only after the 6.4 tag)

Each slice writes its JSONL and summaries under `reports/blue/<slice>/`.
Iteration before the freeze uses `dev` cases only. The confirmatory runs (8.2
for H1, 8.4 for H2a/H2b) use `test` cases only and are executed once, after the
6.4 tag.

- [ ] 8.1 Run oracle self-validation (3.10) over the full corpus and commit the
      exclusion list.
- [ ] 8.2 Run the reference condition (all arms, `blind`, `clean`,
      `code_graph: off`, `retest: off`).
- [ ] 8.3 Run the Arm × Comments grid on `C-dec`.
- [ ] 8.4 Run the exposure slice: all arms, including `baseline-harness`, under
      both `blind` and `full` (`full` = the Red report as-is).
- [ ] 8.5 Run the navigation slice (`code_graph` off vs on) on `C-big` lite,
      only if a graph tool exists by the 6.4 freeze tag.
- [ ] 8.6 Run the contamination slice (`C-pub` vs `C-mut` pairs, plus
      `C-priv`).
- [ ] 8.7 Run the variants slice on `C-var`.
- [ ] 8.8 Run the descriptive `retest` off vs on slice (all arms, reference
      condition otherwise). Depends on 3.11.
