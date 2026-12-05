# Tasks

> **Gate.** Every implementation task below is blocked until
> [ADR-0020](../../../docs/decisions/0020-reliable-red-evidence-handoff.md) is `accepted` and a
> teammate reviews. Until then this change is **planning artifacts only** (proposal, design, spec
> delta, this task list, the proposed ADR). The PR stays **draft**, links the ADR, and carries
> `Closes #<issue>` once the issue is filed. Scope enforcement
> (`GuardedRunner`/`ScopeGuard`/allowlist) is **not** modified. Tests are deterministic (frozen /
> `MockTransport` fixtures, no network, no model). Groups are ordered; each is one reviewable chunk
> (≤ ~half a day) and names the files it touches.

## 0. Planning artifacts (this session, no product code)

- [x] 0.1 Write the proposal, design (decision points + leans), spec delta, and this task list under
  `openspec/changes/reliable-red-evidence-handoff/`, and the **proposed** ADR-0020 with evaluated
  alternatives. Add the ADR-0020 row to `docs/DECISIONS.md`. Verify:
  `openspec validate reliable-red-evidence-handoff --strict` passes and the baseline stays green
  (`pytest`, `ruff check .`, `ares score-check`). **Stop before any `src/ares/` change.**

## 1. The shared contract: one resolver + selector (gates the code work)

- [ ] 1.1 In `src/ares/red/confirm.py`, make a single identity resolver and a single selector
  resolver the shared source of truth: extend the selector to index arrays (e.g. `/data/0/UserId`)
  and document its exact supported syntax (no "full JSON Pointer" claim); add a strict
  resolution mode (exact label; unknown/ambiguous → explicit error) alongside the documented
  tolerant legacy path. Update field docstrings in `src/ares/findings.py` to the one contract
  (`object_path` = request path; `compare_pointer` = response-body selector; `attacker`/`victim`
  = exact provisioned labels). Verify: new `tests/test_confirm.py` cases for array indexing,
  whole-body (`None`) compat, strict-vs-tolerant resolution; whole suite green, ruff clean.
- [ ] 1.2 (DP8) Give `replay()`/`confirm()` a **structured result** — verdict/bool **plus** a stable
  reason code and safe observations — produced by the **single deciding replay** (no second replay).
  Keep back-compat wrappers so existing boolean/verdict callers and every current `tests/test_confirm.py`
  case keep working unchanged. Confirmation **criteria are unchanged**; only the return type grows.
  Verify: a test asserts a denied-attacker / values-differ / inconclusive-control replay each surface
  the right reason from that one replay.

## 2. Reject unknown HTTP identities before dispatch

- [ ] 2.1 In `src/ares/red/http_tool.py` / the `http_request` tool in `src/ares/red/sdk_engine.py`:
  empty identity = intentional anonymous; known label = that account; unknown non-empty label →
  error naming the available labels (no credential) **before** the transport is called. Use the
  shared strict resolver (task 1.1). Verify: `tests/test_http_tool.py` asserts zero transport
  dispatches for an unknown label (via `httpx.MockTransport`) and that empty → anonymous and a
  known label attaches the credential.

## 3. Ownership metadata + preflight + structured feedback + audit trail

- [ ] 3.1 (DP7) Add per-identity **owner metadata** to trusted run config (`src/ares/red/targets.py`,
  and the cli `_parse_identities` / briefing in `src/ares/cli.py`) — safe metadata only (e.g. the
  account's owner id), **never** a credential. Document its compat for findings/configs without it.
  Verify: `tests/test_cli_targets.py` / `tests/test_briefing_label_only.py` assert the metadata is
  carried and no credential leaks into briefing or config.
- [ ] 3.2 Add a preflight step in the submission path (`_emit_finding_body` /`emit_finding` in
  `src/ares/red/sdk_engine.py`, shared helpers in `src/ares/red/confirm.py`): check distinct
  provisioned identities, the `object_path` contract, a present selector where required, the
  **enforced ownership prerequisite** (the victim's trusted owner id equals the owner value the
  selector resolves to in the **victim's own** observation, and the attacker is a distinct account;
  else hold `ownership_unestablished`), and selector resolution against the **identity/path-keyed**
  observed evidence (never-observed → non-blocking `selector_unobserved`, proceed to the fresh
  replay; recorded-but-absent → blocking `selector_unresolved`). Require an explicit selector; remove
  the `/document` default from the new flow; keep whole-body compat for saved findings. Preflight
  **does not confirm**, but a failed hard prerequisite (unknown identity, missing/unresolved
  selector, `ownership_unestablished`) **prevents promotion** to confirmed.
- [ ] 3.3 Return structured feedback: keep the `confirmed`/`needs_validation`/`rejected` taxonomy,
  and add a stable reason code + affected field + safe facts (no credential) for held/rejected
  submissions, drawing replay-origin reasons from the DP8 structured result (task 1.2). Retain each
  submission and its diagnostic in the run's audit history. Verify: `tests/test_sdk_engine.py`
  asserts distinct reasons for `unknown_identity` vs `selector_unresolved` vs `ownership_unestablished`
  vs a denied-attacker replay, and that no credential appears in any diagnostic.

## 4. Bounded correction loop + honest counting

- [ ] 4.1 Let a malformed submission continue the run on **both** engines — replace
  `CustomReActEngine`'s `break`-after-first-`emit_finding` (`src/ares/red/engine.py`) with
  continue-to-budget so correction is symmetric. Apply the DP5 policy: an *identical submission* is
  the normalized tuple (`object_path`,`attacker`,`victim`,`compare_pointer`,`vuln_class`); cap
  identical invalids (lean **2**) — refuse the next with a terminal reason, do not re-run it; a
  changed field or a cleared check is *progress*; a **no-progress guard** (lean **3** consecutive)
  stops further submissions for the run. Link attempts/corrections; count a unique vulnerability once.
  Verify: `tests/test_sdk_engine.py` / `tests/test_engine.py` assert correction-after-diagnostic, the
  identical-submission cap refusing the next, the no-progress guard, linked attempts, and an accurate
  unique-finding count — on both engines.

## 5. Durable contract in context; evidence preservation

- [ ] 5.1 Put the authorized target/objective, provisioned identity **labels**, field definitions,
  the path-vs-selector rule, and the ground-in-observations requirement into `build_prompt`
  (`src/ares/red/engine.py`), so they ride the always-sent system message; optionally echo a short
  contract line in the digest (`src/ares/red/sdk_engine.py` / `graph/digest.py`). Credentials stay
  out of the model context. Verify: a test inspects the messages passed to `ModelClient` AFTER the
  `_CONTEXT_TAIL` window scrolls past and asserts the labels + contract are still present and no
  credential is.
- [ ] 5.2 Preserve the observed parsed evidence the selector resolves against in a small, bounded,
  run-local representation **keyed by run/task, request path, identity label, exchange id, status,
  and observation order** (or reference the replay observations), so preflight resolves against the
  **latest observation matching the submission's (path, identity)** — never the wrong account's or a
  stale response. Expose only a redacted view to the model and shared reports
  (`src/ares/red/http_tool.py`, `src/ares/red/sdk_engine.py`). Audit new exports / graph-visible
  records (`src/ares/red/graph/*`) for accidental credential serialization. Verify:
  `tests/test_http_tool.py` / a graph test assert preflight resolves against the **matching
  identity's** preserved evidence on a body longer than the display cap, and no credential is
  serialized.
- [ ] 5.3 (review note) Keep an **active** finding's supporting evidence retrievable through the
  **graph** after both the transcript tail and the digest's newest-`_MAX_FACTS` window advance:
  anchor the evidence to the finding in the store (`src/ares/red/graph/store.py`,
  `src/ares/red/sdk_engine.py::_GraphRecorder`) so it is fetchable by query, and exempt it from the
  bounded run-local store's eviction while the finding is active (not rejected/withdrawn). The
  digest (`graph/digest.py`) stays a capped view but MAY prefer active-finding evidence. Verify: a
  test accumulates enough turns/facts to push the grounding evidence out of both the transcript tail
  and the newest-`_MAX_FACTS` digest slice, then asserts it is still retrievable via the finding's
  graph anchors and not evicted from the store.

## 6. Graph-coverage invariant

- [ ] 6.1 Confirm (and test) that only a `confirmed` finding anchors an effect-verified endpoint:
  held/rejected/malformed submissions create **no** effect-verified coverage, and scope is checked
  before any network I/O. Mostly a preservation + regression task over
  `src/ares/red/sdk_engine.py::_GraphRecorder` and `src/ares/red/graph/*`. Verify:
  `tests/test_dag_loop_integration.py` / `tests/test_graph_coverage.py` assert a held submission
  adds no effect-verified anchor.

## 7. End-to-end regression tests (the proof this change exists for)

- [ ] 7.1 **Required positive.** Drive `SdkReActEngine.run` through normal context assembly and the
  registered tools with a scripted model and `MockTransport`/frozen fixtures; the real confirmer
  independently replays a valid submission. Assert `confirmed`, the recorded finding, and the
  effect-verified graph tier. (`tests/test_sdk_integration.py` or a new
  `tests/test_evidence_handoff.py`.)
- [ ] 7.2 **Required correction.** Scripted model first emits a BENCH-004-shaped invalid submission
  (path-shaped `compare_pointer`, victim outside the set), inspects the **actual** returned
  diagnostic, then corrects; the corrected submission is independently replayed. Assert the initial
  failure stays auditable, the correction is linked, and the unique-finding count is accurate. Add
  the **sequential two-mistake repair**: fix the victim after the `unknown_identity` diagnostic,
  then the selector after the `selector_unresolved` diagnostic → finally `confirmed`.
- [ ] 7.3 **Edge cases** (vary labels, paths, IDs, JSON nesting so copying the illustrative example
  does not pass): unknown victim; ambiguous identity; unknown HTTP identity with zero dispatches;
  attacker == victim; missing selector; selector recorded-but-absent (`selector_unresolved`);
  never-observed selector proceeds to replay (`selector_unobserved`); **shared authenticated
  catalogue held `ownership_unestablished`**; **ownership metadata unavailable held
  `ownership_unestablished`**; matching generic success flags without resource evidence;
  **denied-attacker replay surfaces its reason (no second replay)**; truncated displayed response
  resolved against the matching identity's preserved evidence; public resource; differing selected
  values; failed authenticated request; anonymous timeout / 429 / 5xx; identical-submission cap +
  no-progress guard; unsupported write claim stays held; scope refusal still effective; synthetic
  credentials absent from model messages, diagnostics, and exports; older saved findings follow
  their documented compat behavior; labels + contract survive context eviction.

## 8. Validation (normal entry points)

- [ ] 8.1 Run the targeted tests, the full suite (`pytest`), `ruff check .`, `ares score-check`
  (keep 6/6, zero false confirmations as the regression baseline), and
  `openspec validate reliable-red-evidence-handoff --strict`. Report: total submission attempts,
  usable submissions, invalid-by-reason, corrections attempted/succeeded, independently confirmed
  replays, held-by-reason, unique vulnerabilities, and provider/infra failures.
- [ ] 8.2 *(Separately authorized — required only for the agent-quality CLAIM, not for the
  deterministic machinery result.)* The claim that the real Red model now submits better evidence is
  an agent-quality claim and needs a benchmark, not a single run: execute
  [BENCH-005](../../../docs/benchmarks/BENCH-005-red-evidence-handoff-autonomous-quality.md) —
  repeated comparable autonomous Kali runs, before vs. after, recording source revision, model,
  engine, context config, target version, account setup, and step budget, and reporting usable
  submissions, invalid-by-reason, corrections attempted/succeeded, independently confirmed replays,
  held-by-reason, unique vulnerabilities, and provider/infra failures (a HTTP 400 makes a trial
  **incomplete**, not a verdict on the fix). Report deterministic and real-model results **apart**,
  each with its sample count and limits. Preserve target state per the operator's instructions.

## Workflow follow-up

- Keep the PR **draft**; link it to ADR-0020 and the issue (`Closes #<issue>`); name this OpenSpec
  change. CI must pass (ruff + pytest + `openspec validate`). One teammate review before merge; a
  human accepts the ADR and merges — never the agent.
- **Separate changes (not here):** the reasoning-model HTTP 400 on the graph-digest path; the
  engine A/B on confirmed verdicts (digest delivery); any write-effect exploitation under an RoE §7
  amendment; a wider credential-storage migration beyond auditing this change's new records.
