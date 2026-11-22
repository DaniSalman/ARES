# Tasks

> Scope: this change only (see proposal.md / design.md). The whole change is one PR
> (`Closes #<issue>`); the groups below are its ordered implementation steps, each
> ≤ ~half a day and independently verifiable. Unit tests inject a **fake `Model`**
> (scripted output items, no network, no key) so CI is deterministic — exactly the
> spike's pattern ([spikes/sdk-loop/spike.py](../../../spikes/sdk-loop/spike.py)); the
> confirmer still runs for real, so a `confirmed` verdict is a genuine executed proof.
> The hand-rolled `CustomReActEngine` stays as the baseline behind `RedEngine`.

## 1. Dependency + config reconciliation

- [x] 1.1 Add `openai-agents` (pinned; the spike used `0.25.0`) to runtime deps in `pyproject.toml`. Verify `pip install -e ".[dev]"` succeeds and `python -c "import agents"` works.
- [x] 1.2 Reconcile the stale "custom ReAct loop we write" wording to ADR-0014 in `openspec/config.yaml` (context lines ~23-25) and the `src/ares/red/engine.py` module docstring (loop now built on the SDK; the model seam stays ours). Verify `openspec validate --all` passes and the docstring names ADR-0014.

## 2. Model adapter — our LiteLLM seam as an SDK `Model`

- [x] 2.1 In `src/ares/red/model.py` add an SDK `Model` adapter (e.g. `LiteLlmSdkModel`) whose `get_response(...)` maps the SDK's `(system_instructions, input, tools, ...)` to the existing LiteLLM `complete()` call and returns a `ModelResponse` (a `ResponseFunctionToolCall` output item for a tool call, else a text message). The OpenAI provider is never imported for inference. Verify a unit test injects a fake `completion_fn` and asserts the adapter returns a `ModelResponse` carrying the expected tool call, with no network and no `OPENAI_API_KEY`.

## 3. The two actions as SDK `@function_tool`s

- [x] 3.1 Implement the `run_command` `@function_tool` (in `src/ares/red/engine.py` or a new `src/ares/red/sdk_tools.py`) whose body calls `GuardedRunner.run(command, target=...)` — scope-guarded, unchanged. Verify a unit test: an in-scope `127.0.0.1` command returns the captured output + exit code; an out-of-scope `target` returns a `REFUSED` observation with **no** subprocess spawned.
- [x] 3.2 Implement the `emit_finding` `@function_tool` that builds the structured `ReplayPlan`/`ProofOfConcept`/`Finding` (reusing `findings.py`) and runs `confirm()`, collecting the verdict-stamped `Finding`. Verify a unit test drives both branches: a cross-identity leak yields `confirmed`; an own-content-only PoC yields `needs_validation`.

## 4. `SdkReActEngine` behind the `RedEngine` seam

- [x] 4.1 Add `SdkReActEngine` (conforming to the `RedEngine` Protocol) in `src/ares/red/engine.py`: build the SDK `Agent` with `instructions=build_prompt(...)` (authorization + scope restated at the TOP), the group-3 tools, and the group-2 `Model`; run via `Runner.run_sync(...)` with `RunConfig(tracing_disabled=True)`; bound by `Objective.max_steps` (catch `MaxTurnsExceeded` → return the partial trace). Verify a unit test with a fake `Model` that always `run_command`s asserts the loop stops at the budget with no confirmed finding, and a second test asserts the rendered prompt restates the authorized target and the "only this target" scope line at the top.
- [x] 4.2 Reconstruct the `{index, thought, action, observation}` JSONL trajectory from `result.new_items` (`MessageOutputItem`/`ToolCallItem`/`ToolCallOutputItem`), and populate `AttackTrace.steps` / `.findings`. Verify a unit test (fake `Model`: one command then a finding) asserts `trace.jsonl` has one ordered entry per step and the `AttackTrace` carries the finding.

## 5. CLI engine selection + docs

- [x] 5.1 Add `--engine react|sdk` (default `react`) to `run-red` in `src/ares/cli.py`, selecting the engine behind `RedEngine`. Verify `ares run-red --engine sdk --target lab001` runs end-to-end against a fake model client (monkeypatched) and exits 0, writing both `findings.json` and `trace.jsonl`.
- [x] 5.2 Document `--engine sdk`, the model-backbone env var, and the tracing-off / no-telemetry behaviour in `README.md`. Verify the documented command runs as written.

## 6. End-to-end integration

- [x] 6.1 Deterministic integration test (skip if `node` absent) mirroring the spike: a scripted fake `Model` emitting the cross-tenant `curl` then the structured PoC, run `SdkReActEngine` against the live `lab001`, assert a `confirmed` IDOR `Finding` whose stored PoC **replays independently** (Alice reads Bob's `CONFIDENTIAL: Globex` document) and whose `trace.jsonl` has one entry per step.

## 7. Real-model hardening (surfaced by the DeepSeek V4 Pro live run)

- [x] 7.1 Round-trip `reasoning_content` for thinking models: `ModelReply` carries it and the adapter replays it on the assistant turn (DeepSeek 400s on the follow-up otherwise). Verify `tests/test_live_fixes.py` (reasoning stashed + replayed).
- [x] 7.2 Record the trajectory live so it survives `MaxTurnsExceeded` (it was discarded). Verify a budget-exhausted run still yields ordered steps with observations (`tests/test_live_fixes.py`).
- [x] 7.3 Give the agent a realistic IDOR briefing (known endpoint + provisioned credentials) via `Objective.briefing`, wired in the CLI — a blind agent cannot discover lab001's single undocumented route. Verify the briefing reaches the model input (`tests/test_live_fixes.py`).
- [x] 7.4 Resolve verbose attacker/victim references in the confirmer (real models write `alice@acme.test (Bearer tok_alice)`, not the bare label); the cross-identity HTTP check is unchanged. Verify `tests/test_live_fixes.py` (verbose labels resolve + replay confirms).

## Workflow follow-up

- Real-model run — **DONE**: DeepSeek V4 Pro (`deepseek/deepseek-v4-pro`) over LiteLLM, inside the Kali VM against lab001, produced a code-confirmed IDOR (Alice reads Bob's confidential document, replayed independently) in 8 steps. This surfaced the group-7 fixes.
- Decide (per design Open Questions) whether to flip the CLI default to `sdk` and/or elevate scope to a deterministic SDK tool-guardrail — separate follow-up changes.
- Archive the change after the project's review requirements are satisfied (`/opsx:archive`), and verify the archived result.
