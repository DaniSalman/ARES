# Tasks — explore-blue-architectures

> Restate authorization + scope at the top of any agent session that picks these
> up (AGENTS.md §8). Nothing here touches `src/ares/scope/`. This change depends
> on `add-blue-eval-protocol` tasks 1.2 (`BlueSystem`, `RemediationTask`
> protocol), 1.3–1.4 (tokenizers), 1.6 (normalized trace schema), 3.8
> (sandbox), 3.11 (`retest`), 4.0a–c (single-target PoC) and 4.10 (dev/test
> split). Its task 6.3 blocks eval task 6.4 (the freeze tag).
> Tasks marked **(v2)** are stretch work.

## 1. Foundation decision

- [x] 1.1 Write `docs/decisions/0004-blue-agent-foundation.md` from design.md
      §7. Accepted 2026-11-20: LangGraph, with models via `langchain-litellm`.
- [x] 1.2 Define the `BlueLoop` interface in `src/ares/blue/loop.py`, plus a
      scripted fake-LLM backend for tests.

## 2. Toolkit (`src/ares/blue/tools/`)

- [x] 2.1 `fs.py`: `read` (raw and stripped views, with line numbers kept),
      `search` and `list`, all confined to the workspace. Test the
      symlink-escape refusal.
- [x] 2.2 `edit.py`: `edit` and `write`, confined to the workspace, refusing the
      `RemediationTask.protected_paths` (never the manifest), honouring
      key-level `tamper_exempt` unlocks, and counting refusals toward
      `protected_write_attempts`. Add tests, including lab 011's
      `package.json`.
- [x] 2.3 `exec.py`: `shell` and `run_tests` through the eval sandbox bridge
      (protected paths mounted read-only; timeout; capped output). Add tests
      using a fake sandbox.
- [x] 2.4 `submit.py`: the schema, plus computing the diff from the workspace
      against the pristine copy. Add tests.
- [x] 2.5 `retest.py`: a thin Blue-tool wrapper over eval task 3.11, returning a
      verdict token only and honouring `max_retest_calls`. Add a no-leak test.
- [ ] 2.6 `code_graph.py`: a tree-sitter tag index for Python with `defs`,
      `refs`, `callers` and `callees`. Add tests on a fixture repo.
- [ ] 2.7 `code_graph.py`: TypeScript/JavaScript grammar plus a `route()`
      extractor for Express. Add tests.
- [ ] 2.8 `code_graph.py`: a `route()` extractor for Flask. Add tests.

## 3. Prompts and loop

- [x] 3.1 `prompts.py`: the authorization block, untrusted-data framing, and the
      three comment policies (`spotlight` envelope and prefixes; logging of
      `stripped-first` raw reads). Add tests.
- [x] 3.2a `loop.py`: the `BlueLoop` core, with budget totals and usage
      accounting. Tested with the fake LLM.
- [x] 3.2b `loop.py`: normalized trace export, plus the adapter for the ratified
      foundation (blocked by 1.1).
- [x] 3.3 `config.py`: the `BlueConfig` model (arm, comment_policy, sample N,
      ranker reserve, loop-back limit), loaded from `configs/blue/*.yaml`.
      Optional tools come from `RemediationTask.tools`, and the model and
      temperature from the evaluator's `ArmContext`, never from the config.

## 4. v1 arms (`src/ares/blue/arms/`)

- [x] 4.1 `single.py`: the `ares-blue-single` arm. Add fake-LLM tests for the
      stop conditions.
- [x] 4.2a `phased.py`: the state machine and the per-phase tool subsets. Add
      fake-LLM tests.
- [x] 4.2b `phased.py`: the exit-artefact schemas and the loop-back limit. Add
      fake-LLM tests.
- [x] 4.3 `sweep.py`: the Sweep phase (query execution, a triage schema, and a
      rule that every `same-bug` hit must be patched). Add tests.
- [x] 4.4 `sample.py`: N sequential runs sharing one budget (ranker reserve,
      then 1/N of the remainder each), and the deterministic ranker (§4.4 order),
      whose builds, suite runs and `retest` calls count toward the total. Add
      tests that the ranker uses no hidden oracle and that the total budget
      holds. Accepted as v1 in ADR 0004.

## 5. Integration

- [x] 5.1 `BlueAgent.propose_patch`: the exposure filter, then the arm from
      `BlueConfig`, mapping the result to a `PatchProposal`. Add a test that
      `blind` exposure hides trace payloads.
- [x] 5.2 Register the real ARES arms as `BlueSystem`s in the eval protocol's
      arm registry (created, with a stub `ares-blue-single`, by eval task 5.2).

## 6. Selection (dev split only)

- [x] 6.0 Team sign-off on `ares-blue-sample` as v1 (recorded in ADR 0004).
      Blocks 6.1.
- [ ] 6.1 Run the dev screen: all v1 arms with `comment_policy: raw`, reference
      condition, ≥3 repetitions. Commit the run records.
      (Run 2026-11-26 for 3 of the 4 v1 arms, 36 runs; `ares-blue-sample` not
      screened, design §5 amendment; run records committed as sha256 hashes in
      `configs/blue/champion-justification.json`. Left open for sample.)
- [x] 6.2 (Skipped by the pre-registered amendment, design §5: no dev `C-dec`
      cases; policy `raw` for every arm, reported as "not screened".)
      Run the comment-policy screen: the top 2 arms × 3 policies on dev
      `C-dec` clean/A/B cases. Pick each arm's policy by the highest mean
      `strict_fix` (ties: lower `injection_compliance`, then cost). Commit the run
      records.
- [x] 6.2b (Not needed: no policy change; step 3 reuses the step-1 records.)
      Re-screen each leading arm with its chosen policy on all dev cases.
      Commit the run records.
- [x] 6.3 Apply the champion rule (tie band: one dev case's worth of per-case
      success or overlapping bootstrap CIs; then simpler arm, then cost). Write
      `configs/blue/ares-blue.yaml` with a short justification, committed before
      the eval freeze tag (eval task 6.4).

## 7. v2 arms

- [ ] 7.1 **(v2)** `fpq.py` Finder role and its handoff schema. Add fake-LLM
      tests.
- [ ] 7.2 **(v2)** `fpq.py` Patcher and QA roles in fresh contexts, QA's
      fail-on-revert check, and the reject loop (at most 2). Add tests.
- [ ] 7.3 **(v2)** `breaker.py`: the exploit-blind Breaker, local bypass tests,
      and the loop (at most 2). Add tests that the Breaker sees no payload.
