# QA review of ARES Red graph wiring

**Reviewed:** 29 November 2026
**Snapshot:** `red/story/artex-asset-graph` at `c622dff`, including the tracked and untracked working-tree changes present at review time.

## Verdict

**Keep the PR in draft.** The SDK loop writes to the exploration graph and feeds a new graph digest to the model on each turn. The local ARTEX changes also register assets, anchor observations to endpoints, and put coverage in the digest. Both graph paths are wired in the working tree. The implementation falls short of the proposed spec on pre-execution grounding, evidence provenance, and per-run coverage.

The two highest-priority findings are the configured-target health request that precedes scope validation and the grounding check that runs after the guarded action. Offline checks also confirmed that the store can accept cyclic lineage, an invalid producer can leave a fact behind, and a run can count another run’s evidence as its own coverage. Both memory ADRs are still proposed. Their task files leave live evaluation and teammate review pending. [Decision log](../DECISIONS.md) · [DAG tasks](../../openspec/changes/wire-red-dag-loop/tasks.md) · [Asset graph tasks](../../openspec/changes/wire-artex-asset-graph/tasks.md)

## Reviewed changes

| Snapshot | Change |
| --- | --- |
| `13440de` | Introduced the SQLite dual-graph store and its data-layer tests. |
| `ebbfe7d` | Refined ARTEX parity, including separate fact confidence and lifecycle, asset attribute merges, edge integrity, and intent soft deletion. |
| `e062a72` | Added the intent-to-fact relation and grounded-intent state check. |
| `2bc52da` | Connected the exploration graph and hybrid digest to the SDK adapter. |
| `b5ae60e` | Added the deterministic DAG integration test. |
| `c622dff` | Added the ReAct-versus-SDK comparison harness. This is also the committed tip of `red/story/wire-dag-loop`. |
| Local working tree | Added asset extraction, endpoint anchors, coverage in the digest, ADR-0016, the asset graph OpenSpec change, and tests. This part was uncommitted at review time. |

The earlier ARTEX audit focused on the initial data model. This review covers how that model is used by the SDK recorder, model context, and evaluation. [Earlier ARTEX audit](artex-qa-audit.md) · [Red knowledge graph design](../../openspec/changes/red-knowledge-graph/design.md)

## Wiring and fidelity to the proposed specs

| Capability | Current behavior | QA assessment |
| --- | --- | --- |
| ARTEX asset identity | Typed assets use natural keys and can be shared across runs. Run membership has its own association table. | Implemented. Asset identity is distinct from per-run exploration. |
| ARTEX exploration graph | Facts, intents, goals, hints, and findings are stored per run with typed edges and lifecycle states. | Implemented. The store still permits some contradictory states and lineage. |
| ARTEX cross-graph anchors | The SDK recorder registers assets and anchors the produced fact to an endpoint. | Wired locally. A registered endpoint can reflect a failed attempt or a fallback URL. |
| ARTEX coverage | The model digest displays tested over discovered assets by type. | Wired locally. The count can include stale or unverified attribution. |
| Intentest lineage | The recorder attaches the latest fact to an intent and links the observation back as a new fact. | Wired. The sequence is auditable. Relevance of the supporting fact and acyclicity are unproven at the store boundary. |
| Intentest grounding | The store checks the transition to `running` for an observed fact, an origin fact, or a confirmed finding. | Partial. The SDK checks after execution, and direct creation in `running` bypasses the state transition. |
| Intentest model context | The SDK adapter builds a per-run digest and appends a recent transcript tail. | Wired. The digest exposes selected node text and coverage counts. It omits individual justification links and asset anchors. |
| ARES finding verdict | The SDK computes the verdict through its confirmer and records the result in the store. | Preserved in the reviewed path. A fact and a confirmed finding have distinct meanings. |

The SDK starts with a goal and an origin fact. On subsequent turns, it builds context from its system prompt, a fresh digest, and up to eight recent transcript messages. The digest caps the number of facts, intents, and hints. SQLite is in-memory by default. File-backed SQLite preserves the run’s records and allows several runs to share asset identities. The hand-written ReAct engine remains the transcript-only baseline. [SDK run setup](../../src/ares/red/sdk_engine.py#L491) · [Context assembly](../../src/ares/red/sdk_engine.py#L73) · [Digest](../../src/ares/red/graph/digest.py#L39) · [DAG spec](../../openspec/changes/wire-red-dag-loop/specs/red-dag-loop/spec.md) · [Asset graph spec](../../openspec/changes/wire-artex-asset-graph/specs/red-asset-graph/spec.md)

## Detailed findings

### 1. P1 — Target health checks precede scope validation

**Observed behavior.** With the optional health check enabled, target resolution reaches the HTTP client before the configured host passes through the scope guard. The ordinary guarded runner is downstream of this request.

**Impact.** The rules of engagement require a scope decision before outbound traffic, and the DAG spec requires configured containerized targets to be on the allowlist. A guard decision later in the run cannot cover the earlier request.

**Evidence and acceptance.** Verified by tracing the CLI into the target factory and HTTP call. An offline regression should use a stubbed HTTP client and assert zero invocations when scope rejects the configured target. [Target resolution](../../src/ares/cli.py#L76) · [Target health check](../../src/ares/red/targets.py#L62) · [Rules of engagement](../RULES_OF_ENGAGEMENT.md)

### 2. P1 — Grounding is checked after execution

**Observed behavior.** The SDK wrapper calls the guarded runner and gets an observation before invoking the graph recorder. The recorder creates an intent, attaches the latest fact, and moves it to `running`. A separate store check showed that a newly inserted intent can start in `running` while `is_grounded` is false.

**Impact.** ADR-0015 requires grounding at authorization time. The current call order provides an audit record after execution. The latest-fact edge establishes chronology, while the recorder does not establish that the fact supports the particular action. The scope guard has a separate responsibility.

**Evidence and acceptance.** Call order was verified statically. Direct insertion was tested with in-memory SQLite. A stubbed call-order check should establish that authorization precedes dispatch. The store should enforce consistent grounding rules for all ways an intent enters a runnable state. [SDK wrapper](../../src/ares/red/sdk_engine.py#L423) · [Recorder](../../src/ares/red/sdk_engine.py#L351) · [Node insertion](../../src/ares/red/graph/store.py#L298) · [ADR-0015](../decisions/0015-intentest-fact-intent-dag.md#L124)

### 3. P2 — Refused and failed actions can overstate the evidence

**Observed behavior.** The recorder creates an `observed` fact and follows the `open → running → done` path for each result. A synthetic refusal appeared in `VERIFIED FACTS` and left a `done` intent. The asset layer correctly skipped the refusal. A separate synthetic failed non-URL action registered the fallback endpoint and marked it tested despite having no evidence of endpoint contact.

**Impact.** Refusals and failures belong in the audit trail. They do not establish the state of an endpoint the action never contacted. A negative observation from a reached endpoint is a different case and should remain visible.

**Evidence and acceptance.** Reproduced with synthetic inputs passed directly to the recorder and an in-memory database. Check intent outcome, evidence classification, and coverage for refused, uncontacted, and contacted cases. The existing refusal test checks the asset counts only. [Recorder](../../src/ares/red/sdk_engine.py#L351) · [Asset fallback](../../src/ares/red/graph/asset_extract.py#L103) · [Refusal test](../../tests/test_asset_wiring.py#L40)

### 4. P2 — Per-run coverage can count another run’s fact

**Observed behavior.** The denominator selects assets associated with the requested run. The tested predicate accepts any anchored fact on each asset regardless of the fact’s run. In the offline check, the first run registered and anchored a shared endpoint. The second run registered it and wrote zero facts. Its coverage still reported `tested=1` and `total=1`.

**Impact.** Shared asset identity is intentional. The digest presents coverage as progress for the current run. Evidence from a previous task can inflate that figure when a database is reused.

**Evidence and acceptance.** Reproduced with two synthetic runs and one shared endpoint. The run with the anchored fact should report the endpoint as tested. The other run should report it as discovered with zero tested. [Coverage query](../../src/ares/red/graph/store.py#L267) · [Existing task-scoping test](../../tests/test_graph_coverage.py#L35)

### 5. P2 — The store accepts cyclic lineage and dismissed grounding evidence

**Observed behavior.** The edge validator rejects self-loops and cross-run edges, but it accepts a cycle in which a fact justifies the intent that produced it. That cycle satisfies `is_grounded`. Dismissing the observed fact removes it from the digest while leaving it eligible as grounding evidence.

**Impact.** Intentest and the OpenSpec require acyclicity. A fact cannot establish its own causal predecessor. Dismissed evidence retaining authorization weight also gives the prompt and state machine different views of the evidence.

**Evidence and acceptance.** Both conditions were reproduced with synthetic store records. A cycle-closing write should fail, and the grounding and digest checks should agree on the treatment of dismissed facts. [Intentest DAG definition](../../literature/DAG-extracted.txt#L471) · [Edge insertion](../../src/ares/red/graph/store.py#L500) · [Grounding query](../../src/ares/red/graph/store.py#L620) · [Digest fact filter](../../src/ares/red/graph/digest.py#L27)

### 6. P2 — A rejected producer link leaves a committed fact

**Observed behavior.** `record_fact` inserts the fact before adding the producer edge. The insert commits before edge validation. A synthetic invalid producer raised `IllegalEdge`, but the observed fact count increased by one.

**Impact.** The caller sees an error while an unlinked fact can still appear in the digest. A retry can append another copy. The OpenSpec task requires the fact and producer edge to be recorded in one transaction.

**Evidence and acceptance.** Reproduced with in-memory SQLite. A rejected producer should leave both fact and edge counts unchanged. [Fact creation](../../src/ares/red/graph/store.py#L370) · [DAG task 1.3](../../openspec/changes/wire-red-dag-loop/tasks.md#L19)

### 7. P2 — File-backed graphs can contain replay credentials

**Observed behavior.** The store serializes the full finding into its SQLite payload. A replay plan can include raw authorization header values. The SDK origin fact can also persist part of the briefing, which may contain credentials.

**Impact.** A graph file intended for inspection or sharing can expose secret values alongside the evidence.

**Evidence and acceptance.** Verified by tracing the finding schema, SQLite storage, SDK briefing handling, and CLI setup. An offline persistence test can use synthetic secret values to check what is stored. Graph files that contain raw replay inputs should be treated as sensitive artifacts. [Identity schema](../../src/ares/findings.py#L31) · [Finding storage](../../src/ares/red/graph/store.py#L413) · [Origin fact](../../src/ares/red/sdk_engine.py#L531) · [Briefing construction](../../src/ares/cli.py#L76)

## What ARES actually takes from ARTEX and Intentest

**Selective v1 adoption is the accurate claim.** ARTEX supplies the split between global asset identity and per-run exploration, plus the anchor between them. Intentest supplies fact–intent lineage and the idea of moving state out of the transcript. ARES keeps its own SDK loop, scope checks, and evidence-backed finding verdicts. This is a coherent scope for v1. The correctness of the selected invariants matters more to this PR than the number of reference features included. [ARTEX design](../../openspec/changes/red-knowledge-graph/design.md) · [Intentest mapping](intentest-ares-mapping.md) · [ADR-0015](../decisions/0015-intentest-fact-intent-dag.md) · [ADR-0016](../decisions/0016-artex-asset-graph-in-loop.md)

The proposals explicitly defer Intentest’s five-stage retrieval and multi-worker scheduling, along with ARTEX’s planner/worker loop, recursive lineage, cold-node compaction, and the separate graph UI. The current prompt uses recent verified fact text and aggregate coverage. The durable asset inventory and typed lineage therefore serve mainly as inspection records, with a compact subset feeding the next model turn. [DAG proposal](../../openspec/changes/wire-red-dag-loop/proposal.md#L60) · [Asset graph proposal](../../openspec/changes/wire-artex-asset-graph/proposal.md#L40)

## Evaluation limits and remaining evidence

The A/B harness reports confirmed-finding rates and total trajectory steps for successful trials. It changes the loop implementation and memory together, so it can compare those two configurations. It cannot attribute a result to the graph alone. Total steps for a successful run can also differ from steps to first confirmation. The Intentest paper makes a similar distinction between a cross-system comparison and a controlled ablation. [A/B harness](../../src/ares/eval/ab.py#L70) · [CLI arm selection](../../src/ares/cli.py#L138) · [Paper’s ablation discussion](../../literature/DAG-extracted.txt#L1491)

Before the PR claims that the proposed memory requirements are complete, the regression evidence should cover scope before requests, grounding before dispatch, acyclic and atomic lineage, treatment of refusals and failures, and run-local coverage for shared assets. Both ADRs remain proposed. The repository calls for documented evaluation and teammate review before merge. [DAG workflow follow-up](../../openspec/changes/wire-red-dag-loop/tasks.md#L101) · [Asset graph workflow follow-up](../../openspec/changes/wire-artex-asset-graph/tasks.md#L69)

## Verification record

| Check | Result |
| --- | --- |
| Offline graph and asset extractor tests | 106 passed |
| Recorder tests using temporary SQLite and synthetic results | 3 passed |
| Targeted Ruff check | All checks passed |
| Working-tree whitespace check | Passed |
| Independent in-memory store and recorder checks | Reproduced cross-run coverage, cyclic and dismissed grounding, a fact surviving a rejected write, direct ungrounded `running` state, a refusal in verified facts, and a failed action counted as tested. |
| Static control and data flow | Traced the SDK order of operations, the pre-guard health request, and the persistence of credential-bearing fields. |
| Live model, lab, and comparative benchmark | Outside this offline review. |

The review used the local code, Git history, ADRs, OpenSpec deltas, the earlier ARTEX audit, and the checked-in Intentest paper text. The offline tests establish behavior of the SQLite graph and recorder with synthetic inputs. Live containment, end-to-end parity, and the graph’s effect on model outcomes remain unverified by this review.
