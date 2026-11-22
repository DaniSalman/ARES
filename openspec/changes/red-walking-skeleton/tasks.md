# Tasks

> Scope: the walking skeleton only (see proposal.md / design.md). The whole change
> is one PR (`Closes #<issue>`); the groups below are its ordered implementation
> steps, each ≤ ~half a day and independently verifiable. Unit tests use a **fake
> model client** (no network) so CI is deterministic; a real-model run is the
> documented manual check in group 6.

## 1. Dependency + model-client seam

- [x] 1.1 Add `litellm` to `pyproject.toml` runtime deps; verify `pip install -e ".[dev]"` succeeds and `python -c "import litellm"` works.
- [x] 1.2 Add a thin model-client seam `src/ares/red/model.py` exposing one `complete(messages, tools) -> ToolCall | text` call wrapping LiteLLM tool-calling, with the model id read from env/config (provisional default, swappable per ADR-0001). Verify a unit test injects a fake transport and asserts the seam returns a parsed tool call without importing a real provider.

## 2. Scope-guarded command execution (`run_command`)

- [x] 2.1 Implement `GuardedRunner.run` in `src/ares/tooling/runner.py`: after `ScopeGuard.check(target)`, spawn the shell command, capture stdout/stderr/returncode with the `timeout`, and return `ToolResult` (replacing today's `NotImplementedError`). Verify a test runs an in-scope command (target `127.0.0.1`) and asserts captured output + returncode.
- [x] 2.2 Refuse + log: ensure an out-of-scope `target` raises `ScopeError` **before** any process spawns, and that every call logs the full command + declared target. Verify a test asserts `ScopeError` on an out-of-scope target with no subprocess side effect, and that the command is logged on an in-scope call.
- [x] 2.3 Document the host-bootstrap tripwire limitation (declared-target check is not egress containment; the container lands next change) in `src/ares/tooling/runner.py` module docstring. Verify the docstring names ADR-0005 and the container deferral.

## 3. Replayable PoC schema + cross-identity confirmer

- [x] 3.1 Extend `ProofOfConcept` in `src/ares/findings.py` with an **optional** structured `replay` payload (ordered HTTP steps: method, path, identity/credential; plus a cross-identity assertion descriptor), keeping `reproduction_vector` prose. Verify existing `Finding` tests still pass and a new test builds a `confirmed` finding carrying the structured payload (the `confirmed`-requires-PoC validator still holds).
- [x] 3.2 Add the confirmer `src/ares/red/confirm.py`: a `replay(poc, target)` that issues the recorded HTTP steps (each scope-checked) and evaluates the cross-identity assertion — object fetched as attacker returns the victim's authoritative content ⇒ hold. Verify unit tests with recorded responses: attacker-content == victim-content ⇒ holds; attacker denied / own-content only ⇒ fails.
- [x] 3.3 Wire the verdict: a held assertion yields `Verdict.CONFIRMED`; a failed/absent one yields `needs_validation`. Verify a test drives both the confirmed and needs_validation branches through `confirm.py`.

## 4. The ReAct engine

- [x] 4.1 Implement `CustomReActEngine` (conforming to the `RedEngine` Protocol) in `src/ares/red/engine.py`: the observe→act loop calling the group-1 model seam, dispatching `run_command` through `GuardedRunner` and `emit_finding` through the group-3 confirmer, bounded by a step budget (provisional default ~25, configurable on `Objective.max_steps`). Verify a unit test with a fake client that always `run_command`s asserts the loop stops at the budget with no confirmed finding.
- [x] 4.2 Build the prompt in `src/ares/red/engine.py` (or `src/ares/red/prompt.py`): an authorization/RoE header naming the only authorized target + the objective + the two action schemas. Verify a unit test asserts the rendered prompt restates the authorized target and the "only this target" scope statement at the top (spec: "Authorization restated to the agent").
- [x] 4.3 Emit the trajectory: append `{index, thought, action, observation}` per step to `trace.jsonl`, and populate `AttackTrace.steps` / `.findings`. Verify a unit test (fake client that runs one command then emits a finding) asserts `trace.jsonl` has one ordered entry per step and the `AttackTrace` carries the finding.

## 5. CLI wiring + lab lifecycle

- [x] 5.1 Add a lab launcher helper (e.g. `src/ares/red/targets.py`) that starts `labs/.../001-broken-access-control-idor/src/app.js` on `127.0.0.1:4001`, waits for health (`GET /api/documents/1` as `tok_alice`), and tears it down. Verify a test starts the lab, sees a healthy response, and confirms the process is killed on teardown.
- [x] 5.2 Wire `run-red --target lab001` in `src/ares/cli.py` (replace the `_not_yet` stub): resolve `Target(base_url, host)` + `Objective(vuln_classes=(IDOR,))` + attacker/victim credentials, start the lab (5.1), run `CustomReActEngine`, write the `Finding` + `trace.jsonl`, tear the lab down. Verify `ares run-red --target lab001` runs end-to-end against a fake model client and exits 0, writing both artifacts.
- [x] 5.3 Document `ares run-red --target lab001` usage and the host-only caveat in `README.md` (or `docs/`). Verify the documented command runs as written.

## 6. End-to-end integration

- [x] 6.1 Deterministic integration test: with a **scripted** agent (fake client emitting the known cross-tenant curl then the structured PoC), run the loop against the live lab001 and assert a `confirmed` IDOR `Finding` is produced, its stored PoC **replays independently** and reproduces Alice reading Bob's `CONFIDENTIAL: Globex` document, and `trace.jsonl` has one entry per step.
- [ ] 6.2 Document a **real-model** manual run (one capable tool-calling model via env/config) in the change notes: the command, expected confirmed finding, and that a non-confirming run correctly yields `needs_validation`. Verify by running it once and recording the trace path. (Manual: a live model is non-deterministic, so it is not a CI gate.)
