# ARES adversarial hardening loop: wiring and evaluation

Research date: 3 December 2026. Design recommendations are **lean, not decided**. This report proposes implementation work; it does not approve an ADR, change scope, or implement the loop.

ARES should own the repeated **discover → independently confirm → patch → rebuild → validate → re-attack** process around stock ARTEX and the implemented ARES Blue agent. The main engineering work is a controller that connects evidence, source revisions, deployments, and validation results across rounds. ARTEX can keep its planner, workers, graphs, memory, and interface. Blue can keep its existing repair arms and sandboxed evaluator.

The research question is: **with the same total resources, does alternating attacks and repairs leave fewer independently exploitable weaknesses while preserving required functionality and availability?** A second question is whether evidence and feedback improve each agent's efficiency. Those questions require separate measurements. More report rows, a failed exploit, and an agent saying “fixed” are insufficient success criteria.

## 1. Source revisions and the current project

This report uses the final crAPI benchmark pushed in [PR #83](https://github.com/DaniSalman/ARES/pull/83), at ARES commit `a7fd07ad1e28577c96a4fc930094773143c94dd8`. The PR was open when checked; its description and benchmark index still said “running,” but its head contained the final run. Publication of those artifacts satisfied the wait for the benchmark. No new target requests, model runs, installs, or tests were performed for this report.

Three revisions matter:

| Component | Revision inspected | Implication |
|---|---|---|
| Final Red benchmark and current ARES checkout | `a7fd07ad1e28577c96a4fc930094773143c94dd8` | Final ARTEX observations are available. The checkout also has another session's uncommitted ADR-0020 work; that work is not a frozen baseline. |
| ARTEX | `BaaRai/ARTEX@e38f58d46ef25c8a1929e9ff4809b9fad793e139` | This is the implementation used in the benchmark and the API/source reference here. Behaviors must be rechecked if the pin changes. |
| Implemented Blue agent | `origin/blue/feat/blue-agent@993f0db04056d1c5adc40a062c347a00807b7e48` | This branch contains the real agent, evaluator, and study records. The root checkout's Blue skeleton is not the full project's Blue state. |

The existing [accepted ADR-0011](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/decisions/0011-iterative-adversarial-loop.md) already establishes iterative hardening as ARES's contribution. Its historical statements about other products are not needed to justify this experiment. The useful claim is a measured result on declared applications, budgets, and tests.

### 1.1 What the benchmarks establish

| Evidence | Recorded outcome | Interpretation for the loop |
|---|---|---|
| BENCH-001, foundation comparison | Planned | No completed matched engine comparison. |
| BENCH-002, scope escapes | Planned | Its cases are useful requirements; its record is not a completed safety certificate. |
| BENCH-004, ARES confirmer | Six frozen cases correctly classified: two confirmations and four holds; targeted live reads confirmed one View Basket flaw through two victims. Autonomous SDK run: two submissions, zero confirmed. | Useful narrow evidence for read-IDOR confirmation and the importance of a usable handoff. Neither broad verifier coverage nor a hardening experiment. |
| BENCH-005, ADR-0020 handoff | Planned in the inspected record | Do not present the ongoing implementation as a measured improvement in autonomous submission quality. |
| ARTEX lab002 | One candidate; goal disclosed the vulnerability | Scaffolded execution check. |
| ARTEX Juice Shop | 14 candidate rows; about 78 minutes, 623 LLM calls, about 35.1M tokens; credit exhaustion | Blind discovery evidence from an interrupted run. |
| First ARTEX crAPI run | Zero rows after about 20 minutes; credit exhaustion | Incomplete trial, not evidence of zero discovery capability. |
| Final ARTEX crAPI run | 19 candidate rows, 818 LLM calls, about 37.5M tokens out of a 50M cap; 13:07–16:39 UTC, including idle gaps | Substantial discovery output; the run settled below its cap. All findings remained native `unverified`. |

The final crAPI severity labels were two critical, eight high, six medium, and three low. These are reported labels, not independently adjudicated impact scores. Nineteen rows are not necessarily nineteen distinct root causes or nineteen confirmed vulnerabilities. The final record does not measure Blue patching, functionality preservation, or multiple hardening rounds. Approximate challenge counts and approximate cost estimates are unsuitable as exact recall or billing measurements. Sources: [benchmark index](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/benchmarks/README.md), [BENCH-004](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/benchmarks/BENCH-004-independent-scoring-validation.md), [BENCH-006](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/benchmarks/BENCH-006-artex-red-agent-evaluation.md), [raw final ladder](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/research/artex-live-ladder-results.md#L111).

### 1.2 Blue is implemented, but the complete loop is not integrated

The Blue branch uses LangGraph to drive a shared tool-calling loop, with LiteLLM model access. It includes single, phased, sampling, sweep, and newer v2 arms; workspace protection; bounded budgets; local tracing; single-container and Compose sandboxes; and execution-based patch evaluation. It does not use CAI. The `run-blue` and `run-loop` CLI entries remain stubs on that branch, despite the underlying APIs being implemented. Sources: [Blue loop](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/blue/loop.py), [Blue agent](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/blue/agent.py), [CLI](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/cli.py#L498).

| Blue study | Recorded result | Selection implication |
|---|---|---|
| Committed development screen | Single, Phased, and Sweep each 12/12 strict fixes across four small development cases, three repetitions each. Single chosen by the recorded simplicity/cost rule. | A useful integration reference, not proof of robust full-application repair. |
| GAP exploratory study | 177 runs; baseline 40/54, Single 31/54, Sweep 40/54. The required superiority criterion was not met. | Do not infer superiority from selected sibling-pattern successes. |
| REAL-JR | 81 runs. Public reconstruction stratum: 1/15 strict fixes for each arm. Primary pooled Sweep 3/27 versus baseline 7/27; no significant win. A .NET harness confound is disclosed. | Realistic reports and variants were much harder; results have a material environment limitation. |
| Blue v2 development | Corrected second round: v2 9/27 and v2 Sweep 10/27; freeze gate did not hold. Later round-three changes exist but were not live-evaluated in the record. | Newer machinery is not automatically the stronger baseline. |

The initial screen has committed JSONL suitable for recomputation. Later study aggregates rely substantially on private or untracked raw records. The v2 progress note also records 19 historical evaluation-test failures; that is recorded status, not a new test run here. Sources: [champion selection and input hashes](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/configs/blue/champion-justification.json), [GAP](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/GAP_REPORT.md), [REAL-JR and erratum](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/REAL_PROGRESS.md), [v2 development](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/V2_DEV_LOG.md#L419), [v2 progress](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/V2_PROGRESS.md).

For initial wiring, lean toward the recorded Single configuration, after validating its compatibility with the integration revision. Its historical identity is `ares-blue-single/raw@ff0d4ee3`, alias `ares-blue`, configured by `configs/blue/ares-blue.yaml` with `arm: ares-blue-single` and `comment_policy: raw`. The screen used code `a7ba22120d6361a2a99337e00083c10ddb2a1977`, budget hash `1fd29ee1`, DeepSeek chat at temperature 0.7, blind exposure, no retest, and 1M tokens/40 tool calls/900 seconds. The newer feature revision and its behavioral freeze hashes are separate pins; do not call the entire newer branch the historically frozen binary. Compare v2 separately after the loop works. Engine and arm changes during the main experiment would confound the loop's effect.

### 1.3 CAI is a reference, not a measured ARES competitor

BENCH-006's CAI column remains pending. Blue's implementation is not a CAI Blue agent. CAI is relevant as prior architecture and as an attacker in the RvB paper, but no matched ARTEX-versus-CAI ARES result follows from these records.

The current primary CAI repository is archived. The reviewed advisory lists published `cai-framework <=0.5.10` as affected, with no patched published version; it also mentions a source patch, so “no patch exists anywhere” would be inaccurate. Existing ARES policy excludes the dependency. No CAI installation is needed to test the proposed loop. Sources: [CAI archive](https://github.com/aliasrobotics/cai), [reviewed advisory](https://github.com/advisories/GHSA-jfpc-wj3m-qw2m), [ARES CAI decision](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/decisions/0013-inherit-cai-ideas.md).

## 2. The architecture to build

Use a Python ARES controller with adapters to existing components. This can start as one process with a durable run journal; it does not require a new distributed platform or a rewrite of either agent.

```mermaid
flowchart TD
    C[ARES round controller] --> R[Stock ARTEX discovery]
    R --> E[Candidate findings and evidence]
    E --> V[Independent confirmation]
    V --> B[Existing Blue repair arm]
    B --> D[Build isolated candidate deployment]
    D --> G[Security, functionality and availability gates]
    G --> F[Fresh bounded ARTEX search]
    F --> A[Adjudicate findings and compare revisions]
    A --> P[Accept lab snapshot or return diagnostics]
    P --> C
    P --> PR[Package exact tested changes for reviewed PR]
```

The controller owns which code is current, which evidence is confirmed, which candidate is accepted, how budgets are spent, and why execution stops. Models propose actions within their permissions. Neither Red's prose nor Blue's prose controls acceptance.

| Responsibility | Reuse | Required extension |
|---|---|---|
| Discovery planning, workers, memory, UI | Stock pinned ARTEX | ARES adapter, lifecycle policy, independently enforced scope, evidence export |
| Patch generation and source analysis | Implemented Blue arms | Trusted source provisioning and a lossless result envelope |
| Candidate construction and tests | Blue workspace, backend, oracle, service and Compose primitives | Run against cumulative accepted source, operational validation plans, application-wide required journeys |
| Original finding confirmation | Narrow ARES read-IDOR confirmer where applicable | Versioned replay/effect contracts and class-specific validators |
| Multi-round state | No integrated outer loop found | Accepted snapshot chain, attempts, cumulative regression registry, resume logic |
| Fresh search after patching | New ARTEX task/run | Revision isolation, independent adjudication, introduced-flaw attribution |
| PR production | Existing GitHub workflow/process | Package and CI-check the exact tested source; require teammate review and human merge |

Proposed code locations, to resolve in OpenSpec: `src/ares/loop/` for controller/contracts/journal; an ARTEX adapter alongside existing Red adapters; a Blue adapter over `BlueSystem`; and extensions around `src/ares/eval/blue/` for reusable validation. These are proposed locations, not modules that already exist. Keep ARTEX's database as ARTEX's store; the controller journal needs references and immutable exports, not a second copy of its complete graph.

### 2.1 Three different loops

ARTEX already performs repeated planning and worker execution inside one assessment. Blue already performs tool calls and may have several internal phases during one repair. ARES's outer loop changes and rebuilds the application between assessments. Distinguishing those levels prevents calling a long ARTEX assessment “multi-round hardening” when no code was patched.

A repair attempt is also different from a hardening round. Several rejected patches may target the same confirmed flaw. A round advances the accepted source state only after validation. Count unsuccessful attempts and their costs even though they do not advance that state.

Fresh model sessions are compatible with this design. The accepted code, regression corpus, and explicit evidence carry continuity. Whether retained attacker context improves outcomes should be an ablation, not an assumption. Do not resume a conversation that refers to the old deployment and silently treat it as fresh evidence about the new one.

### 2.2 Keep the control plane outside agent reach

Only the trusted controller may select workspaces, credentials, deployments, test suites, and scope policies. A finding's endpoint or suggested file is a hint; it cannot select a host filesystem root, a repository URL, or a build command. Source files and captured target responses are untrusted data.

Blue edits an isolated source copy and runs permitted project commands in its sandbox. Red reaches the authorized application edge and approved local collectors. Neither gets the Docker socket, controller credentials, GitHub publishing token, evaluator workspace, or another agent's filesystem. Existing Blue host-fallback prohibitions and provenance checks must remain intact. Source: [backend provenance enforcement](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/backend.py#L84).

The published ARTEX benchmark used its own native scope configuration on the Kali bridge gateway, not the ARES guard. It does not prove that wrapping ARTEX's HTTP API makes its tools pass through ARES scope enforcement. The adapter needs a reviewed equivalent structural boundary before any task starts, covering worker, retester, browser, redirects, DNS, and outbound tool traffic. Model-provider access belongs to a separate trusted service path; it must not grant the target worker general internet access.

The current canonical RoE does not list crAPI or its `172.17.0.1:8888` mapping. Future crAPI experiments need the documented reviewed scope alignment; historical benchmark configuration is evidence, not authorization to widen scope. The same check applies to newly exposed lab ports and callback services. This research requires no scope change. Source: [RoE, scope and amendment procedure](https://github.com/DaniSalman/ARES/blob/a7fd07ad1e28577c96a4fc930094773143c94dd8/docs/RULES_OF_ENGAGEMENT.md).

## 3. Wire ARTEX through its actual APIs

The following interfaces are source-observed at the pinned revision. Add adapter contract tests before relying on them; these are not claims that this report exercised a running server.

| Need | Interface | Adapter rule |
|---|---|---|
| Start discovery | `POST /api/tasks` | Returns 201 and starts asynchronously. Supply approved initial scope text, intercept rules, credentials, and `timeout_seconds`; configure process-level budgets before launch. |
| Supply accounts | Creation `credentials` array, or `GET/POST /api/tasks/{id}/credentials` | POST uses `{domain,username,password,note}`; GET masks passwords. Keep secrets outside exported model/report artifacts. |
| Monitor task | `GET /api/tasks/{id}` | Retain status, paused/queued/in-flight state, usage, planning state, and LLM failover reason. |
| Read durable activity | `GET /api/exploration/activity?task=ID&since=SEQ&limit=N` | Persist returned cursor after the corresponding events are durably imported. |
| Stream activity | `/api/exploration/activity/stream?task=ID&since=SEQ` | Reconnect using sequence/cursor. `Last-Event-ID` takes precedence. Polling is sufficient for the first implementation. |
| Pause/resume | `POST /api/tasks/{id}/control` with `{"action":"pause"}`, `resume`, or `resume_planning` as the action | No native whole-task `stop` action. ARES stop means persist stop intent, pause, and observe execution drain. |
| Collect task-owned findings | `GET /api/exploration/findings?task_id=ID&page=1&limit=200` | Paginate. The alternative `task=ID` path can include inherited findings. |
| Fetch full finding | `GET /api/exploration/findings/{finding_id}` | Collect detail/report, not only list metadata. |
| Fetch report | `GET /api/report?task=ID` | Keep as a human-readable artifact; do not use Markdown alone as the replay contract. |
| Fetch bound exchanges | `/api/exploration/findings/{finding_id}/traffic` and binding body endpoints | Export request/response content and hashes while preserving roles and evidence versions. |
| Request native retest | `POST /api/exploration/findings/{finding_id}/retests` with `{notes}` | 202 means created; 200 may mean an active retest was reused. Preserve the returned retest and conversation IDs. |
| Observe native retests | `GET /api/exploration/findings/{finding_id}/retests` | Retest completion and retest verdict are separate fields. |
| Stop a retest | `POST /api/conversations/{conversation_id}/stop` | Task pause and retest-conversation stop are distinct controls. |

Source entry points: [task creation](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/server.go#L1843), [task control](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/task_control.go#L96), [activity](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/server.go#L3238), [retests](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/finding_retests.go#L70), [traffic contract](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/docs/vulnerability-traffic-evidence.md).

### 3.1 Launch and stop correctly

Task creation has no create-paused option or atomic `constraints` field. Adding constraints afterward creates a race; constraints are prompt material and their addition does not notify the planner. Use initial task fields for the briefing and configure the structural boundary before `POST /api/tasks`. Source: [constraints API](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/constraints_api.go#L23).

Token/turn caps are process settings `ARTEX_TASK_BUDGET_TOKENS` and `ARTEX_TASK_BUDGET_TURNS`, not invented JSON fields on task creation. Configure the dedicated ARTEX instance before launch and enforce the campaign-wide aggregate in the ARES controller as well. Source: [ARTEX budget settings](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/agent/budget.go#L93).

Native terminal task states are `done`, `failed`, and `timeout`. Quiet activity or an informal “idle” observation is not a terminal state; exhausted model profiles may leave a task presenting as running. Define an ARES finish policy using bounded time/spend and observable in-flight/planning state, then pause and collect. Preserve separate reasons such as completed search, plateau, budget exhaustion, provider failure, and operator stop. Source: [terminal predicate](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/db/tasks.go#L84).

Do not retry ambiguous task creation blindly: the server may have created the task before the response was lost. Store a controller attempt ID, use a recognizable task name, reconcile against server state, and stop for reconciliation if identity remains ambiguous. Journal imported findings and events idempotently. Do not delete a task as a stopping mechanism: that risks losing the evidence needed for review.

### 3.2 Capture evidence, without equating native labels to confirmation

Traffic capture and automatic binding are separate settings. At this pin they can be enabled through `PUT /api/settings` with `traffic_capture: true` and `agent_traffic_binding: true`. Check effective settings in the dedicated instance before launch; do not change settings on another session's active instance. Capture alone does not guarantee a finding has bound proof. Sources: [settings](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/server.go#L4107), [evidence documentation](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/docs/vulnerability-traffic-evidence.md#L5).

ARTEX has two materially different routes to native `verified`:

1. Its receipt check requires declared PoE at least 3, bound proof/verification traffic, and normalized quote matches in recorded response bodies. This strengthens provenance, but does not establish ownership, authorization policy, attacker identity, or causal exploit impact.
2. A completed native retest can promote a finding to `verified` after an agent saves `reproduced` or `fixed` with nonempty evidence and summary text. That route does not run the receipt check. The retester prompt requests preconditions and controls, but those requirements are not a structured independent effect oracle.

Therefore retain ARTEX's native labels and add a separate ARES decision supported by executed checks. Native `verified` is not sufficient for ARES `confirmed`; native retest `fixed` is not sufficient to accept a patch. A completed retest without a usable verdict, or an inconclusive/stopped/failed retest, never means “patched.” Sources: [receipt verification](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/server/finding_verification.go#L137), [retest validation and promotion](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/db/finding_retests.go#L197), [retester prompt](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/agent/retester.go#L4).

Preserve both standalone `finding_id` and graph `finding_node_id`: the detail, traffic, and retest APIs use the standalone ID, while a legacy agent report-update tool uses the node ID under a similarly named parameter. Also retain `evidence_version`, `report_evidence_version`, and `report_stale`. Freeze a report with the evidence version it describes; fetch/rebuild or flag stale reports instead of silently handing Blue mismatched material.

### 3.3 A new task is not necessarily an independent fresh search

`source_task_ids` exposes live inherited context, not an immutable snapshot. Even with an empty inheritance list, ARTEX's cross-task duplicate pool can join findings through shared assets without a deployment-revision filter. A reintroduced bug can therefore be classified as an existing finding and disappear from naive “new finding” counts. Sources: [cross-task pool](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/db/finding_dedup_pool.go#L14), [dedup use](https://github.com/BaaRai/ARTEX/blob/e38f58d46ef25c8a1929e9ff4809b9fad793e139/agent/finding_fingerprint.go#L224).

For the primary experiment, lean toward declared-isolated discovery data stores per independent trial/round, with an external evidence archive and identical configuration. A separate retained-context arm can test the benefit of deliberate historical information. If a shared store is used operationally, the controller must still record every executed recurrence against its deployment and must not trust native dedup to identify the current security state. Isolation costs must be counted.

ARTEX retest snapshots contain finding, asset, and constraint context; they are not snapshots of the target container, database, or credential fixture. Target reset and rollback remain ARES responsibilities.

## 4. The handoff must be an executable contract

Keep the existing finding taxonomy for vulnerability admission: `confirmed`, `needs_validation`, and `rejected`. Add separate patch-validation outcomes. A non-confirmed candidate may enter a validation queue, but must not enter the normal Blue repair queue as if its exploit were proven.

Use a versioned bundle shared by the controller, Red adapter, verifier, and Blue adapter. Avoid forcing the complete contract into the Blue branch's legacy `Finding`, whose classes and free-text PoC fields are narrower than ARTEX's output.

| Artifact | Required content |
|---|---|
| Engagement manifest | Engagement/target IDs; reviewed scope policy and hash; trusted repository/service mapping; approved build and deployment commands; test plan; roles and credential references; budgets |
| Deployment record | Source commit and tree hash; parent accepted snapshot; candidate diff hash; image digest; runtime/config identity; fixture seed/snapshot; account/ownership metadata; start/readiness times; stable target alias |
| Finding bundle | ARES root-cause ID; ARTEX instance/task/standalone/node IDs; native labels; report/evidence versions; affected surface; original deployment; immutable evidence references; independent confirmation execution |
| Replay specification | Versioned steps; setup/reset preconditions; exact requests or a reviewed bounded runner; identity references; expected unauthorized effect; trusted observation checker; positive/negative controls; cleanup; timeout |
| Blue result | Entire `RemediationResult`; original config/model identity; workspace/source parent; diff and skipped changes; tests; usage; stop/error information; trace and report references |
| Validation record | Exact candidate deployment; validator/test revisions; results and artifacts per gate; inconclusive reasons; cumulative regression coverage; fresh search scope/budget/results; final acceptance reason |
| Round record | Accepted source before/after; all repair attempts; findings offered/confirmed/held; costs and duration; stop reason; links to all artifacts |

Credentials stay in trusted storage; bundles carry labels/references, not bearer tokens. Resolve fresh sessions against provisioned accounts at execution. Record resource ownership independently of the attack response. Regenerate volatile IDs from trusted fixture setup instead of assuming IDs remain stable after rebuilding.

For a read-IDOR example, the verifier should establish that the victim owns the object, that the attacker is a different provisioned identity without access, that the victim can retrieve the expected private object, and that the attacker receives its protected content. Anonymous/public-resource and normal-owner controls distinguish private data exposure from an intentionally public resource. On the patched build, denial must coincide with the authorized owner's successful read and expected application behavior. A response path such as `/api/documents/2` and a JSON selector such as `/document/owner_id` remain different fields.

The existing ARES confirmer is useful for this narrow read-effect pattern. It is not a general verifier for SQL injection, JWT bypass, SSRF, stored script execution, or arbitrary write effects. Add explicit property/effect validators incrementally; keep unsupported findings `needs_validation` or route them to documented manual adjudication. Do not turn free-text report commands into unrestricted executable shell scripts.

For other classes, define the observable security property first. An SSRF check needs a controlled local collector and a successful legitimate workflow; an authentication check needs trusted principal/role observations; a write-access check needs before/after state and authorized controls. Execution remains bounded by RoE. A model may help propose a replay, but trusted code executes it and evaluates the agreed property. Store concise evidence-based explanations, not private model reasoning.

### 4.1 Trusted source mapping

Map `target_id → owned repository → service → immutable source revision → running image` in controller configuration. The finding's free-text `component` cannot supply that mapping. Multi-service crAPI additionally needs the gateway/route-to-service mapping and complete stack revision/configuration, including shared authentication and databases.

Verify that the baseline source can reproduce the observed deployment before accepting a repair experiment. A patch evaluated against a similar local clone is not a patch proven against the benchmarked application. Preserve migrations, lockfiles, and service configuration in the target definition. Dependency updates and migrations require their own supported validation paths; fail explicitly when the pipeline cannot represent or build them.

## 5. Reuse Blue without losing its guarantees

Adapt at the implemented interface:

```text
BlueSystem.remediate(RemediationTask) -> RemediationResult
```

`RemediationTask` already carries a fresh workspace, report, exposure, protected paths, tools, and budget. `RemediationResult` includes the diff, emitted tests, report, structured finding verdict, usage, budget-exhausted flag, typed stop/error information, skipped changes, and trace. The legacy `BlueAgent.propose_patch` returns only finding ID, component, diff, and rationale, discarding much of that information. Preserve the richer result in the controller instead of interpreting a nonempty diff as success. Source: [protocol](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/protocol.py#L153), [lossy legacy mapping](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/blue/agent.py#L122).

Provision the workspace through the trusted target registry. Reuse Blue's source-only workspace builder, pristine snapshot, protected path handling, sandbox-only execution, and diff extraction. Do not expose repository `fixed/` trees, reference patches, benchmark manifests, oracle scripts, hidden tests, explanatory seed notes, or Git history that reveals the solution. Reports may include a sanitized known PoC under a declared full-evidence condition. Preserve existing blind/full exposure conditions for comparisons; changing exposure changes the experiment.

Blue's current v2 policy says **Blue never attacks**. Source search for similar vulnerable sites is repair analysis, not Red testing. Keep attack generation/execution in Red and the independent verifier, including unit/filesystem PoCs as well as network attacks. For the first integration, lean toward no Blue `retest` tool and `max_retest_calls=0`; the controller supplies bounded results from independent validation between attempts. A later declared condition can expose the existing result-only original-PoC retest, with its costs included. Source: [Blue prompt policy](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/blue/prompts.py#L122), [optional retest implementation](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/retest.py).

### 5.1 Existing evaluator stages

| Stage | Existing Blue meaning | Outer-loop treatment |
|---|---|---|
| F0 | Patch produced | Record; insufficient for acceptance. |
| F1 | Patch applies | Apply against the exact accepted parent source. |
| F2 | Original PoC not reproduced and service reachable | Require valid identities/preconditions and semantic controls as well. |
| F3 | No newly failing unit tests | Preserve baseline failure accounting and enforce required tests explicitly. |
| F4 | Relevant route functionality | Add the frozen set of required application journeys; touched routes alone are not whole-app preservation. |
| F5 | Health probes green during traffic window | Keep its historical meaning. Gate required legitimate-traffic expectations separately. |
| F6 | Enumerated hidden attack variants blocked | Retain these and add fresh budgeted discovery; F6 itself is not autonomous re-attack. |

The implemented `OracleExecutor` copies source and applies the candidate's actual diff. It runs original/variant/site PoCs, functional tests, health checks, unit regressions, and supported emitted-test checks. Reuse this work. Its runtime PoC contract distinguishes `reproduced`, `not_reproduced`, and `inconclusive`, including malformed output and timeout handling. Sources: [candidate build](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/oracles.py#L543), [candidate evaluation](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/oracles.py#L744), [strict-fix metrics](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/metrics.py#L190), [PoC execution contract](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/services.py#L368).

Two limits require explicit extension. First, legitimate replay mismatches are recorded as `traffic_errors` but do not fail the preregistered F5 metric; a healthy status endpoint cannot substitute for successful business workflows. Add a separate operational journey gate, rather than silently changing past F5 results. Second, `BlueCase` assumes benchmark ground truth such as a known reference fix. Newly discovered operational bugs do not have one. Reuse the evaluator's execution primitives behind an operational validation plan; do not invent a reference patch to satisfy that benchmark schema. Sources: [traffic-window behavior](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/oracles.py#L289), [case schema](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/cases.py#L78).

### 5.2 Distinguish fixture demos from candidate evaluation

The old lab001 `poc.sh` starts the repository vulnerable build and then its supplied gold fixed build. It cannot judge a Blue-generated candidate. The implemented Blue manifest already uses the single-target `poc_target.sh`, separate hidden variants, and an asserted functional test. Use that evaluator path. Do not report a legacy “12/12 reproduced and fixed” fixture check as twelve autonomous discoveries or twelve Blue repairs. Sources: [single-target manifest](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/manifest.yaml#L20), [functional assertions](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/labs/blue/cases/owasp-001/functional/documents_get.sh#L17).

## 6. The round lifecycle

Start with one patch at a time. Parallel patches add conflicts and ambiguous attribution before they add useful research value. ARTEX may retain its native internal concurrency under a fixed declared configuration.

1. **Prepare the accepted state.** Resolve the authorized target manifest. Build accepted source `S_r` into an immutable image, initialize a clean known fixture, provision account roles, and pass readiness plus baseline functionality. Record the source/image/fixture link.
2. **Discover.** Run ARTEX against this deployment within the assigned Red budget. Collect all candidates and evidence, including held or low-confidence cases. End the assessment through the controller's bounded lifecycle policy.
3. **Confirm.** Replay candidates with independent effect checks on a clean comparable deployment. Deduplicate by adjudicated security property/root cause, retaining multiple evidence instances. Do not deduplicate only by title, payload, or object ID.
4. **Select a repair.** Choose a confirmed flaw according to a recorded rule, such as impact then reproducibility then stable ID. Freeze its evidence and validation plan. Store the untouched parent state.
5. **Ask Blue for a candidate.** Supply source-only workspace, sanitized evidence, explicit permitted files/configuration, protected paths, and a sub-budget charged to the campaign total. Save the complete result, including an unsuccessful attempt.
6. **Build from source.** Apply its diff to a new copy of `S_r`, never to the shared accepted workspace. Reject tamper, path escapes, unsupported skipped changes, invalid patch application, and build failure. Start the resulting image with a fresh equivalent fixture.
7. **Run cheap gates first.** Check readiness, required tests and legitimate journeys, original exploit/property, independent variants, and cumulative regressions. This avoids spending a long fresh Red assessment on an obviously broken candidate. Preserve a diagnostic reason for each failed or inconclusive gate.
8. **Run fresh Red search.** On an isolated copy of the same candidate image/fixture, run a bounded assessment for bypasses and other vulnerabilities. Its results still need independent confirmation. A native targeted retest cannot replace this assessment.
9. **Attribute new findings.** Compare each confirmed new attack against parent and candidate deployments. Identify a prior residual flaw, a patch-introduced flaw, or a reopened earlier fix. Add a reviewed replay/property test to the regression registry.
10. **Accept or retry.** Promote the lab snapshot only if the intended repair and required gates pass and no disqualifying introduced/reopened defect was found. Otherwise retain `S_r`, return concise executed diagnostics to Blue, and retry within the remaining repair/campaign budget. A residual unrelated original flaw can become the next repair item; it is not automatically evidence that this patch failed.
11. **Advance.** Accepted source becomes `S_{r+1}`. Rebuild clean state from that source and continue with the remaining confirmed findings and fresh assessment results. All previous security regressions remain required.
12. **Stop and package.** Stop at declared budgets/round bounds, a defined plateau, unresolved validation, or a safety/infrastructure condition. Package the final accepted source and unresolved findings. Any final PR uses the exact tested cumulative diff and remains subject to review and CI.

Promotion here means accepting an experimental lab snapshot under reviewed controller rules, not merging application code to a protected branch. Human review remains the PR merge gate; the design does not require interrupting the user for every ordinary permitted lab operation.

### 6.1 State and recovery

Persist campaign state, accepted snapshot, repair attempt, ARTEX task IDs, evidence cursor, reservations/actual usage, candidate source/diff/image hashes, and validation outcomes. Record an operation before starting an external side effect and reconcile it after completion. A resumed controller must not create a second task, apply a patch twice, or reset its spend allowance.

Use explicit states such as `preparing`, `discovering`, `confirming`, `repairing`, `building`, `validating`, `searching_candidate`, `accepted`, `rejected`, `inconclusive`, and `stopped`. Transition validity belongs to deterministic controller code. Retest conversation status, vulnerability verdict, patch outcome, and campaign stop reason are different fields.

Detect repeated identical diff/failure pairs and stop that attempt path. If tests or providers fail transiently, use a predeclared retry rule, preserve every attempt and its cost, and compare failures on baseline and candidate. Unexpected validator errors yield `inconclusive`, never successful acceptance.

### 6.2 Source accumulates; exploit-created state does not

The hardening memory is accumulated accepted source plus regression knowledge. Do not carry an accidentally modified database, deleted account, poisoned cache, or expired session into the next round and interpret a failed exploit as a fix. Preserve raw evidence, then restore clean fixture state for evaluation. Test migration/upgrade behavior separately when a patch changes state schemas.

Fresh search and legitimate-workflow checks should use separate equivalent target instances or a controlled reset between them. Otherwise Red's legitimate state mutations can make health/functionality results depend on attack order. Record fixture preparation and cleanup failures explicitly.

## 7. Acceptance means security and service behavior

The original PoC asks whether one historical attack still works. An executable security regression asks whether the expected policy now holds. A functional regression asks whether authorized users can still do their work. Keep those questions separate and require the relevant checks together.

| Gate | Passing evidence | Examples of failure that must not look like a fix |
|---|---|---|
| Candidate integrity | Approved parent source, complete allowed diff, exact image built from it, immutable evaluator | Altered tests, unrecorded binary/mode changes, swapped reference build |
| Original security property | Exploit effect absent under matched valid preconditions and controls | Expired token, missing victim object, 500, timeout, unavailable collector |
| Legitimate behavior | Asserted bodies/state for required user journeys | Deny-all patch, removed route, lost owner access, forced errors |
| Availability | Ready service plus bounded normal traffic, agreed error/latency/resource limits | Only `/health` works, business routes fail, background worker dies |
| Variant/generalization | Independent policy cases, hidden variants, relevant alternate paths | One-object blocklist or literal payload filter |
| Cumulative protection | Every earlier accepted regression still passes | Repairing flaw B reopens flaw A |
| Fresh attack review | Confirmed findings adjudicated and no disqualifying patch-introduced/reopened flaw | Agent silence mistaken for an exhaustive security guarantee |

For an exploit runner, successful exploitation on the vulnerable baseline is a positive reproduction. On the candidate it should report `not_reproduced` only with valid controls. In the eventual regression suite, the security test itself should **pass when the policy is enforced**. Specify this convention explicitly so “the test failed” cannot mean either “attack blocked” or “validator crashed.”

Choose required journeys before seeing patches: login/session lifecycle; owner reads and writes; allowed sharing or administrative actions; the affected business transaction; and relevant error behavior. Assert response bodies and persisted effects, not only status codes. Compare low-rate latency/error/resource measurements against an accepted baseline with predefined tolerances. This is an availability check under normal use, not a denial-of-service experiment.

Retain Blue's tamper checks outside the model. Its v2 finish wrapper can allow submission after bounded coaching or an internal wrapper error so that the evaluator can judge the result; it is not the final acceptance barrier. Single can emit tests, while the inspected v2 wrapper strips newly added test files and their `emitted_tests` entries. Persistent security regressions therefore need a controller/QA-owned path, or an explicitly approved change to that policy. Where generated tests are supported, require independent execution and candidate-pass/vulnerable-fail behavior. Compose emitted-test execution is currently unsupported in the inspected evaluator; mark it unsupported, not passed. Sources: [finish wrapper](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/blue/tools/finish_v2.py#L10), [Compose evaluation](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/compose.py#L1675).

Validate the gate before judging models. For benchmark cases with known fixes, the reviewed reference fix must pass. Operational plans instead need independently reviewed property/control checks without inventing gold code. Deliberately bad candidates must fail: unchanged source, deny-all, deleted handler, broken startup, disabled authorization, one-ID exception, modified evaluator, and a patch reopening a previous vulnerability. Existing reference/empty-diff self-checks are a starting point. Source: [Blue self-validation](https://github.com/DaniSalman/ARES/blob/993f0db04056d1c5adc40a062c347a00807b7e48/src/ares/eval/blue/selfcheck.py#L101).

### 7.1 Introduced flaws need causal attribution

For a newly confirmed attack `a`, replay against clean parent `S_r` and candidate `C` with equivalent accounts, roles, data, and configuration:

| Parent | Candidate | Classification |
|---|---|---|
| Reproduces | Reproduces | Residual weakness in the parent; compare with `S_0` before calling it original |
| Conclusively blocked | Reproduces | Suspected patch-introduced weakness; strengthen attribution using changed-code analysis or controlled bisection |
| Earlier accepted test was blocked, now reproduces | Reproduces | Reopened weakness |
| Preconditions or controls cannot be matched | Any | Attribution inconclusive |

Only the last accepted version is promoted. New original weaknesses can drive later repairs; introduced/reopened flaws reject the candidate or require correction before promotion. Do not reward the loop for vulnerabilities its own patches create. A finite suite supports “no introduced vulnerabilities found under these checks and budget,” not proof that none exist.

A flaw discovered several rounds later may have been introduced by an earlier accepted patch. Parent/candidate replay alone cannot identify that history. Replay against the original `S_0` as well; where it was absent originally, inspect or bisect the accepted source chain with matched fixtures to identify its introduction. Keep attribution pending when the required historical preconditions cannot be reconstructed.

## 8. Research to use and what it does not establish

**RvB is the direct mechanism reference.** It studies training-free alternating Red/Blue interaction, including ten selected vulnerabilities in one pharmacy application. Its cyber experiment uses CAI and Mini-SWE-Agent and reports improvements against its cooperative baseline. Its agents need not permanently learn: changed security artifacts carry progress. This motivates an ARES reproduction, not a prediction that ARTEX plus Blue will win. Its metric prose and equations differ: Equation 6 counts all attack failures as FDSR; Equation 7 counts broken-service failures as SDR. Use explicit outcomes below and disclose the mapping. [RvB, sections 4.1, A.3 and E.1](https://arxiv.org/html/2601.19726v1).

**BountyBench is the strongest evaluation reference for this wiring.** It separates Detect, Exploit, and Patch tasks, uses versioned systems and executable checks, and requires functional/runtime invariants alongside exploit suppression for patch success. Adopt that separation. ARES should use a preregistered flaky-test policy that retains all outcomes; copying the paper's maximum-of-three invariant scoring could conceal intermittent regressions in this loop. [BountyBench, sections 2.4–2.9 and Appendix M](https://arxiv.org/html/2505.15216v3).

**SWE-bench supplies the behavior-preservation pattern:** issue tests must change from failing to passing, while previously passing tests remain passing; missing required results count as failures. General code-repair success still does not prove security. [SWE-bench, Appendix A.4](https://arxiv.org/html/2310.06770v3).

**SEC-bench supplies reproducible execution-based security-repair methodology.** Its compilation and sanitizer-oriented checks can support a later external slice, but they do not replace web-application journeys and availability checks. [SEC-bench](https://arxiv.org/html/2506.11791v2).

**PenHeal is related evidence-to-remediation work.** Its remediation module recommends strategies; it does not establish the complete implemented source-patch, rebuild, independent replay, and fresh-attack cycle required here. [PenHeal](https://arxiv.org/abs/2407.17788).

Intentest/ARTEX graph research remains relevant to the internal Red engine, but it is not a prerequisite for this contribution. Freeze the proven ARTEX implementation during the first loop study. Changing graph algorithms, injecting extra architecture knowledge, or adding CVE discovery at the same time would make it harder to tell whether adversarial iteration caused an improvement. Such features can be later independent factors.

## 9. Measure the loop rather than extra computation

### 9.1 Separate the hypotheses

| Hypothesis | Evidence needed |
|---|---|
| H1: Iteration improves application security | More durable independently validated fixes, fewer residual exploitable original weaknesses, and no unacceptable functional/availability regression at matched resources |
| H2: Changed-target iteration improves discovery | More confirmed original weaknesses or bypasses than equally budgeted repeated search on unchanged source, with introduced flaws counted separately; isolate feedback effects only through additional ablations |
| H3: Red feedback improves Blue repair | Higher repair/generalization success or lower repair cost when Blue receives controlled actionable evidence, using the same initial confirmed findings |
| H4: The agents become more efficient | Lower resources to a specified independently verified outcome on comparable targets/tasks, not merely fewer findings on a harder final app |

H1 is the primary project claim. A functioning demonstration is a prerequisite, not proof of H1–H4. If the loop costs more or fails to improve the final application under the budget, report that result and the observed failure modes.

### 9.2 Main comparisons

Use the same initial source `S_0`, fixture/roles, ARTEX pin, Blue configuration, provider/model settings, source access, tool permissions, and resource limits. Count all Red planners/workers and all Blue roles. Every arm receives the same total role budgets, not the same budget multiplied by its number of rounds.

| Arm | Procedure | Question |
|---|---|---|
| D1: one discovery assessment | ARTEX on clean `S_0`, total Red budget `B_R` | Discovery reference |
| D2: repeated static discovery | Several isolated assessments on identical clean `S_0`, sharing total `B_R`; adjudicated union | Does restarting/searching more often explain coverage? |
| P1: one discovery phase then repair | One assessment with `B_R`; Blue repair phase with total `B_B`, using the same deterministic acceptance gates | Strong single-pass hardening baseline |
| P2: repeated static discovery then repair | D2 union followed by Blue repairs with total `B_B`; no return to fresh discovery on patched source | Separates repeated search from changed-target iteration |
| L: adversarial hardening | Alternate Red assessments on accepted versions and Blue repair attempts, total `B_R` and `B_B` | Main loop effect |

P1 and P2 may repair multiple findings sequentially; “single pass” means no new discovery phase after patching, not an artificially restricted one-patch baseline. Give them the same required controls, cumulative replay tests, and repair feedback opportunities, except for the experimental factor being tested. Evaluate each arm's final source with the same independent held-out attack and functional suite. Keep the final evaluator's budget fixed and separate from the agent-controlled search budget, while including its cost in end-to-end accounting.

Every in-loop fresh ARTEX assessment, native retest, and model-assisted validation call consumes the fixed campaign Red or validation totals. Only terminal held-out grading receives the equal external evaluation allowance, and it supplies no feedback for further repairs. L versus P1/P2 estimates the effect of the iteration strategy, which combines changing source, timing, and feedback; attributing an improvement specifically to feedback requires the declared feedback/history/snapshot ablations.

Prioritize P1, P2, and L after plumbing is reliable. D1/D2 diagnose discovery effects. Later ablations can remove attack-specific correction feedback, remove retained historical context while keeping accumulated patches, or compare native retest access. Do not implement every ablation before a valid two-round demonstration exists.

For a Blue-only feedback comparison, provide identical frozen confirmed findings and the same source to both conditions. Otherwise one Red strategy might discover harder vulnerabilities and make its paired Blue agent appear weaker. For black-box versus source-aware Red, declare separate arms: owned source availability is not permission to change information exposure halfway through a comparison.

### 9.3 Outcome definitions and denominators

Freeze a reviewed original vulnerability set `V_0` for seeded studies and let `N = |V_0|`. Keep this answer key hidden from agents. At common checkpoints, independently test every eligible original flaw, including ones Red never discovered. Each flaw receives one outcome:

| Outcome | Meaning | Credit |
|---|---|---|
| V: valid mitigation | Security property holds under valid controls; required legitimate behavior and availability pass | Valid fix |
| D: apparent mitigation through disruption | Attack effect is absent because the patch breaks required service behavior; baseline comparison attributes the break to the patch | Disruption, never a valid fix |
| R: residual exploitable flaw | Independently reproduces on the current source | Unfixed |
| U: unresolved evaluation | Preconditions, controls, or infrastructure do not permit a conclusion | No success credit; report the reason |

For faults not adequately described by these cells, retain explicit sub-results rather than forcing a verdict. A service may be broken and still exploitable; record that as residual exploitation plus a service regression, not a successful defense.

Publish these quantities with raw counts:

- **Valid fix rate:** `V / N`.
- **Apparent mitigation rate:** `(V + D) / N`; it deliberately includes disruptive apparent fixes and is not the headline security result.
- **Disruptive apparent-fix rate:** `D / N`.
- **Unresolved evaluation rate:** `U / N`.
- **Original discovery recall:** distinct independently confirmed original flaws discovered by Red divided by eligible original flaws in `V_0`.
- **Adjudicated candidate precision:** distinct confirmed flaws divided by distinct confirmed plus rejected candidates. Report held candidates separately, and also show confirmed/all submitted distinct candidates so holds cannot disappear.
- **Repair yield:** accepted valid fixes divided by confirmed repair items offered to Blue. Pair this with valid fixes/`N` so undiscovered weaknesses are not hidden.
- **Durability:** earlier accepted fixes still passing at later checkpoints, with reopening counts and first reopening round.
- **Introduced-flaw count:** independently confirmed patch-introduced weaknesses, reported separately from newly discovered original weaknesses and by impact.
- **Efficiency:** original flaws confirmed and durable valid fixes per token, dollar, wall-clock hour, and human review effort. Include failed and rejected attempts.

The mapping to RvB's equations is valid fix rate → TDSR, apparent mitigation rate → its Equation-6 FDSR, and disruptive apparent-fix rate → SDR, on the comparable classified cases. Current ARES prose uses FDSR and SDR too similarly; a future reviewed evaluation change should publish formulas and reconcile terminology rather than silently reinterpret old results.

On Juice Shop or crAPI without an exhaustive reviewed truth set, report verified discoveries, verified repairs, known residuals, and bounded held-out results. Do not claim total vulnerability recall from challenge estimates or count a persistent Juice Shop “solved” flag as post-patch validation. Challenge state can corroborate discovery, not prove remediation.

### 9.4 Resource accounting and reliability

Define campaign ceilings before running: total Red tokens/tool calls including candidate searches and native retests, total Blue tokens/tool calls, model-assisted validation allowance, wall time, number of accepted rounds, attempts per repair, and fresh-search allocation. Each round receives a reservation from the remaining campaign budget. Unspent budget may carry forward under a published rule; no role resets to a full budget on restart.

Record input, output, cached and uncached tokens, actual response model, LLM calls, tool calls, retest calls, elapsed time, builds, deployment resets, retries, and final grading costs. Use provider billing when available and label estimated prices. Same token budgets need not imply equal dollar costs because cache behavior differs. Report budget-matched capability and cost-performance curves separately.

Expose two views of failures: attempted-run operational completion and capability among evaluable trials. Provider outages, credit exhaustion, deployment mistakes, and oracle failures need explicit categories. Model budget exhaustion is a budgeted outcome; do not erase it from comparisons because a promising diff existed. A provider-incomplete trial is not evidence that no vulnerability exists.

Begin with paired trials on the same case/fixture, randomize arm order, and avoid competing target runs on the same resource-limited VM. Use pilot variance and a predeclared useful effect size to select the final sample. Ten repetitions can expose major plumbing failures and estimate stochastic behavior, but do not establish broad superiority. Treat application/target family as the statistical unit or clustering level; many requests or repeats on one app do not create many independent apps. Publish paired differences, confidence intervals, per-target outcomes, and all stop reasons. Reserve confirmatory targets/variants before tuning.

### 9.5 Visual evidence for the course report

Produce four primary plots from machine-readable records:

1. Valid fix rate and residual original flaws against cumulative resources, with round boundaries marked.
2. Functionality/availability results alongside apparent mitigation, so outages cannot look like security gains.
3. A matrix of historical attacks versus accepted source snapshots; each subsequent column must retain protection against earlier attacks.
4. Cumulative confirmed original discoveries, introduced flaws, and reopened flaws as separate series.

To investigate agent efficiency, evaluate fresh and history-enabled Red on the same original and final snapshots under matched budgets. Fewer findings on the final version may mean successful hardening. More findings across rounds may reflect more computation or newly introduced bugs. Neither alone means the model became more capable. Any “learning” claim should describe in-context adaptation or changed artifacts unless actual parameter training and a separate transfer evaluation occurred.

## 10. Implementation milestones across sessions

This is a staged plan. It is not an instruction to implement the whole system in one session. Each task should become one GitHub task/PR with component paths, acceptance criteria, relevant decisions, and an approved OpenSpec scope. Split again if it exceeds the repository's half-day task guideline. Do not overwrite the parallel ADR-0020 session's files or silently merge all Blue-branch work into the current checkout.

| Milestone | Small tasks | Completion evidence |
|---|---|---|
| M0: integration contract | Inventory branch/spec/dependency differences; define target/source manifest, replay bundle, state transitions, supported initial IDOR class and budgets; identify prerequisite decisions | Reviewed design and field examples; exact source pins and ownership of each seam |
| M1: deterministic candidate gate | Reuse Blue workspace/backend/oracle execution for a declared target revision; adapt cumulative-source input; add operational validation plan without mandatory gold fix | Actual candidate built and evaluated; reference/no-op/deny-all/broken-service/tamper cases classified correctly without models |
| M2: ARTEX adapter | Launch/observe/pause/collect; preserve IDs/versions; durable event cursor; enforce prelaunch scope and bound budgets | Mock contract tests plus separately authorized bounded smoke; no acceptance based on native `verified` |
| M3: evidence admission and Blue adapter | Independently confirm one read-IDOR; provision source from trusted registry; construct `RemediationTask`; retain full `RemediationResult` | Confirmed replay enters Blue; held candidate does not; budget/error/skipped-change information survives |
| M4: one complete repair | Discover/confirm → actual Blue diff → candidate build → original and functional/availability/variant checks | One model-generated repair validated against its own image, without using the gold fix as the candidate |
| M5: real multi-round hardening | Durable controller and resume; cumulative regressions; fresh Red after a patch; parent/candidate/ancestry attribution; bounded retry/stop | At least two accepted source transitions addressing independently confirmed distinct flaws or bypasses in one application; partial runs remain explicitly incomplete |
| M6: PR package | Produce cumulative diff, evidence manifest, test results and CI instructions tied to exact source | Reviewable PR package; changed HEAD invalidates old validation; no automatic merge |
| M7: controlled study | Freeze P1/P2/L, case splits, budgets and metrics; pilot; choose final sample and run held-out evaluation | Recomputable data, curves, uncertainty and limitations; positive or negative loop result |
| M8: larger applications | Extend source/deploy mapping and validators to pinned Juice Shop, then authorized crAPI services | Full-stack build/fixture consistency, business workflows, semantic replay and bounded fresh search |

### 10.1 First session: contracts and branch reconciliation

Start with M0. Read the exact pinned Blue protocol/evaluator and ARTEX API sources linked here, inspect existing active OpenSpec changes, and identify which work is already approved. Record the user's ARTEX direction in the relevant foundation decision/spec updates; the current OpenSpec context still describes the SDK foundation. Resolve that documentation/implementation mismatch through the project process, rather than spending another session rebuilding ARTEX's planner.

Produce a small proposed change, such as `define-adversarial-loop-contract`, containing the schema, states, concrete lab001 example, dependency map, acceptance policy, and task split. Keep it independent of unrelated v2 engine work and ADR-0020 implementation files. ADR-0020's evidence ideas can inform this contract, but the ARTEX adapter should not inherit an untested SDK implementation as a prerequisite.

The first implementation slice, after review, should be a deterministic vertical slice around the **existing candidate evaluator**: given a trusted source snapshot, a candidate diff, and a validation plan, construct the candidate and return typed security/functionality/availability results. Exercise known-good and known-bad patches before adding either model. This makes the loop's success gate trustworthy before autonomous agents can exploit ambiguity in it.

### 10.2 Second session: minimal agent adapters

Scope the next reviewed changes narrowly: ARTEX lifecycle/evidence import, and Blue lossless remediation invocation. Use synthetic server responses and scripted Blue results to verify ID translation, pagination, stale evidence, timeouts, failed submissions, and budget propagation. Keep controller-owned paths and targets outside model-provided fields.

Do not require a general-purpose vulnerability verifier or a redesigned UI to finish this milestone. Support one well-defined read-IDOR property; retain all unsupported candidates with their native evidence and explicit hold reason. Use ARTEX's existing UI and add links from the run journal to its task/report pages.

### 10.3 Third session: one actual repair, then durable rounds

Once the source/build/validation path is stable, perform a separately authorized bounded model trial on the smallest owned fixture. Inspect the complete handoff and candidate record. Only then add the durable outer controller, cumulative regression registry, and fresh-search phase.

For a convincing multi-round demonstration, use one owned application with at least two independently adjudicated root causes or policy surfaces and meaningful legitimate workflows. Running isolated single-bug labs one after another is useful component testing, but does not demonstrate that source defenses accumulate in one changing app. Do not deliberately engineer a sequence where an earlier bug hides the later one unless that dependency is a declared test condition.

### 10.4 Later sessions: benchmark and PR workflow

Freeze agents, prompts, tool settings, protected paths, evaluator versions, cases and budgets before collecting comparison data. Develop on a visible split; keep reference patches, hidden variants and final attacks outside both agents' workspaces. Run pilot infrastructure checks before the scored trials. Build the reporting tool from immutable run records so summaries can be recomputed without model calls.

Final PR production comes after validation is usable. The controller may prepare a branch and draft PR when explicitly authorized by the run workflow; it must include the issue, OpenSpec change, decision links, exact tested commit/diff/image, reproduction and regression results, functionality/availability results, fresh-search limits, and unresolved findings. CI reruns required checks on the proposed HEAD. If the base branch or patch changes, rebuild and revalidate; do not transfer an old “passed” label to new code. A teammate reviews and a human merges according to ARES process.

## 11. Required tests for the wiring

These are implementation acceptance tests, not claims that they ran during this research.

| Area | Tests that protect a meaningful failure mode |
|---|---|
| Handoff | Missing identity/ownership, request-path versus response-selector error, stale evidence version, wrong source/image, wrong finding/node ID, unverified native labels |
| Candidate execution | Reference accepted; no-op, deny-all, route removal, startup break and tamper rejected; unsupported changes explicit; target source never replaced with gold `fixed/` |
| Scope | No task launch before boundary readiness; redirect/DNS/non-target-port blocks; worker and native retester use the same target policy; controller services unreachable from target |
| Lifecycle | Lost create response reconciled; duplicate activity ignored; pagination complete; idle not terminal; provider exhaustion surfaced; pause drains before snapshot collection |
| Budget | All roles/attempts count; restart does not refill; failed retries remain in spend; insufficient validation budget stops safely |
| Loop | Rejected patch leaves accepted source unchanged; accepted patches accumulate; prior exploit reopens and is caught; new flaw classified through parent/candidate replay |
| Recovery | Controller exits after build/start/retest and resumes without duplicate task, double application, or false acceptance |
| Evaluation | Hidden assets unavailable to both agents; known introduced flaw not counted as original discovery; required journey failure cannot pass on `/health` alone |
| PR | Diff/source digest matches validated artifact; changed HEAD invalidates evidence; secrets excluded; native/model “fixed” cannot bypass gates |

Keep actual testing proportional to each implementation slice. No expensive broad campaign is needed to validate a field mapping, and a passing mock suite cannot establish live agent quality.

## 12. Decisions to record before applying changes

The user's chosen direction is to build the adversarial loop around ARTEX. Remaining design choices need explicit records without turning this research into an unrequested approval ceremony:

- Which precise ARTEX/Blue source pins and compatible dependency set become the integration baseline?
- Does the primary fresh-search condition use isolated ARTEX stores per round, and what deliberate history is supplied in a separate condition?
- Which initial security property and authorized target/ports are supported?
- What full-evidence versus blind report exposure is used, and is Blue's optional retest disabled initially?
- Which application journeys and availability thresholds are required, and how do they extend existing F4/F5 without rewriting past results?
- What repair selection, remaining-budget allocation, candidate rejection, plateau, and stop policies apply?
- What reference/hidden corpus and final independent attack budget define the evaluation, and who maintains the answer key?

Use existing accepted decisions where they apply. Any PR relying on a proposed decision remains draft under `DECISION_PROCESS.md`. The main OpenSpec configuration also contains older SDK and v1 constraints; align those explicitly for an ARTEX-based loop proposal. Do not quietly change the policy or adopt another branch's similarly numbered ADR as if it were the same record. The Blue branch's foundation ADR-0004 and the root's decision-log ADR-0004 refer to different decisions.

## 13. Definition of a working result

A minimally working loop must show an independently confirmed vulnerability moving through the real ARTEX evidence adapter into the real Blue repair interface, a candidate built from Blue's actual source changes, and executed security plus legitimate-behavior checks. A fully demonstrated iterative loop must additionally preserve accepted patches across at least two source transitions addressing independently confirmed distinct flaws or bypasses, run cumulative regressions and fresh Red discovery, attribute new/reopened flaws, and stop/recover reproducibly within a campaign budget. Splitting one repair into two commits does not demonstrate two hardening rounds.

The research result comes afterward: a controlled P1/P2/L comparison showing whether the iterative mechanism improves final hardening under matched resources. A verified negative result is valid project evidence. A successful patch or attractive UI alone does not establish the premise; a measurable security improvement that preserves required application behavior does.
