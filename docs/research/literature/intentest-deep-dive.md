# Intentest Deep Dive — "Staying on the Attack Path: Structured State for Long-Horizon Automated Penetration Testing"

> Source: `literature/DAG-extracted.txt` (17 pages, page markers `===== PAGE N =====`) and `literature/DAG.pdf`.
> arXiv:2609.07344v2 [cs.CR], 18 Sep 2026 (PAGE 1). Authors: Weizhe Wang, Yitong Zhang, Yao Zhang (corresponding), Xiaoqiang Di, Zhigang Li, Bin Wu, Guangquan Xu — Tianjin University et al. (PAGE 1).
> System name: **Intentest**. Core artifact: a persistent **fact-intent directed acyclic graph (`Fact-Intent DAG`)**.
> All page citations below use the extraction's `PAGE N` markers. Garbled/ambiguous extraction is flagged `[inferred]` or `[unclear in extraction]`.

---

## Executive summary

Intentest is an LLM-based automated penetration-testing agent that attacks the two failure modes of long-horizon LLM agents — `context forgetting` (early critical facts lost as the context window is truncated/diluted) and `intent drift` (the agent falls into aimless, repetitive exploration and deviates from the goal) — by **externalizing long-horizon state out of the LLM context window onto a persistent, immutable `Fact-Intent DAG`** (PAGE 1). In the DAG, verified network states are stored as **immutable fact nodes** and exploration directions are expressed as **intent edges bounded by predecessor facts**, so the agent can only advance along causally-inherited paths (PAGE 1-2, 4). The system is a **three-layer architecture**: (1) a `fact-intent mapping layer` holding global state, (2) a `task scheduling and allocation layer` providing `two-phase degradation recovery` and `multi-dimensional adaptive load balancing`, and (3) an `intent retrieval and prediction layer` producing tactical priors via a `top-down five-stage filtering algorithm` (PAGE 1, 4). On a real-CTF benchmark (>10 vuln types, three difficulty levels) Intentest reaches **88.2% overall** and **75.0% on hard tasks**, beating the strongest baseline VulnBot (44.1% / 25.0%) by ~44 and ~50 points (PAGE 1, 9-10); an ablation removing only the intent module leaves the solvable-task set unchanged but cuts successful-task rounds ~33% (medium) and ~48% (hard) (PAGE 1, 11). It is built on top of the open-source **Cairn** framework (PAGE 2 ref [16], acknowledgment PAGE 16).

---

## 1. Problem framing: context forgetting and intent drift

- **Context forgetting** (PAGE 1-3): an agent accumulates observations over many steps, but the LLM context window limits how much history it can attend to. "Existing LLMs… tend to neglect early critical facts because of attention dilution and context-window limits" (PAGE 1-2). In pentest, "current decisions often depend heavily on a micro fact obtained dozens of steps earlier (e.g., the discovery of an intranet segment or the acquisition of a specific database credential)" and vanilla agents "easily lose early critical facts as their context windows are progressively truncated during long interaction sequences that contain large amounts of ineffective trial-and-error and redundant network logs" (PAGE 3).
- **Intent drift** (PAGE 1-3): once facts are lost, "the agent falls into aimless, repetitive exploration" (PAGE 1); it "performs sustained ineffective operations on local network nodes and can deviate completely from the penetration goal set at the outset" (PAGE 3). The paper cites a dedicated intent-drift-detection reference [10] (PAGE 2).
- The paper explicitly ties these to a **POMDP** view of pentest: topology, ports, firewall rules are partially hidden; the agent maintains a belief state `b_t` which traditional methods keep in the linear context window and lose on truncation (PAGE 3-4).
- Two further motivating problems (PAGE 3-4):
  - **Runtime reasoning / operation-boundary control risks** — classical planning falls into logical deadlock on 0-day/closed-source protocols; LLMs given direct tool access are exposed to **indirect prompt injection attacks (IPIA)** that embed malicious instructions in payloads/logs to induce "destructive intent" (e.g., unauthorized DB deletion). Most systems lack intent-based mandatory access control.
  - **Limits of retrieval (RAG) and static fine-tuning** — RAG is a "stateless, local text-similarity retrieval mechanism" that cannot capture strict causal inheritance across time steps; it introduces redundant historical reports via weak word overlap, inducing "causal association hallucinations" and "macro intent" fragmentation. SFT on purified public reports suffers "survivorship bias" (the real error-troubleshooting process is removed), so the model binds a target to a single finding and loses re-planning ability when the environment changes slightly.

Worked examples of these failures appear in the failure analysis (Section 6, below) and the two SQL-injection case studies (Section 5.5).

---

## 2. The Fact-Intent DAG data model (central focus)

Intentest grounds the model in a **Belief-Desire-Intention (BDI)** framing mapped onto cybersecurity (PAGE 4):

- **`Goal`** — "the macro-level static end state that the system expects to achieve, such as obtaining domain-controller privileges" (PAGE 4). Set at agent initialization / authorized by the user.
- **`Action`** — "a concrete command directly executed by the underlying engine, such as a port scan with specific flags" (PAGE 4).
- **`Intent`** — "the core hub connecting macro-level goals and fine-grained actions, representing a tactical commitment, subject to constraints, that the agent makes to advance the penetration based on the currently known state" (PAGE 4).

### 2.1 Fact nodes

- **Definition**: graph nodes are "immutable, objectively verified network facts" (PAGE 4). `F = {f1, f2, ...}` is "the set of verified immutable fact nodes" (Definition 1, PAGE 4).
- **What they store**: "security topology information that has been verified and is immutable" (the `fact table`, PAGE 4) — verified network states (topology, service versions, ports, credentials, etc.).
- **Where they come from**: produced only by executed verification. A fact enters the graph via a **back edge** after an intent succeeds and the worker "successfully verifies a vulnerability and writes back the data" (PAGE 4-5). "Every new fact must be verified by execution before it enters the graph" (PAGE 7).
- **Immutability / lifecycle**: facts are immutable once written. Writing a new fact "is equivalent to updating `b_t`" (the belief state) (PAGE 4). Facts themselves have no FSM — only intents do.

### 2.2 Intents — node AND edge (pin-down)

This is the one point where the paper is **internally inconsistent in wording**, so be precise:

- The **Definition 1 formalism treats intents as nodes**: "`I = {i1, i2, ...}` … the set of intent nodes" and the DAG is the quadruple `G = (F, I, E_{f→i}, E_{i→f})` where paths "alternately pass through fact and intent nodes" (PAGE 4). The FSM (Definition 2) is explicitly the "Four-State FSM of **Intent Nodes**" (PAGE 4-5).
- The **prose and abstract treat intents as edges**: "the model's exploration directions are strictly defined as intent edges (Intent) constrained by predecessor facts" (PAGE 2); "the directed edges connecting nodes represent intents constrained by predecessor facts" (PAGE 4); "exploration directions are constrained as intent edges bounded by predecessor facts" (PAGE 1).
- **Reconciliation [inferred]**: The consistent reading is a **bipartite alternating structure** where an intent is reified as a node that sits *between* facts, with a `front edge` coming into it from predecessor fact(s) and a `back edge` leaving it to the new fact(s) it produces. Colloquially the paper calls the whole "fact → intent → fact" transition an "intent edge." So an intent is modeled as a node in the formal graph (it has state, an FSM, a row in the `intent table`), but functions as a directed hyper-edge from predecessor facts to successor facts. This matches the `intent-source` bridge table (below) that lets **one intent be jointly triggered by multiple predecessor facts** — i.e., hypergraph semantics.

- **What an intent stores**: "the directed paths of single-step causal actions" (the `intent table`, PAGE 4). It records a single-step causal action, its predecessor facts (via the `intent-source` bridge table), its FSM state, and a heartbeat timestamp.
- **How it is constrained by predecessor facts**: "an intent can be written into the intent table only if it is triggered by already verified fact nodes" (structural precondition validation, PAGE 6; restated PAGE 7). This is the enforcement mechanism against injected/hallucinated intents.

### 2.3 Edge / relation types

From Definition 1 (PAGE 4):

- **`front edges` `E_{f→i} ⊆ F × I`** — "the set of front edges that trigger intents from facts." They "restrict the feasible actions to the subset of A supported by verified facts" (PAGE 4).
- **`back edges` `E_{i→f} ⊆ I × F`** — "the set of back edges that produce new facts after an intent succeeds." "each back edge that writes a new fact is equivalent to updating `b_t`" (PAGE 4).
- `E = E_{f→i} ∪ E_{i→f}` is the full edge set.
- Additionally, the intent-graph construction layer (Section 3) produces **cross-graph links / cross links** when merging the offline intent graph with the live attack graph (PAGE 7-8). These are a separate construct in the cognitive/retrieval layer, not part of the core persistent DAG's `E`.

### 2.4 Acyclicity

- "`G` is a DAG under the edge set `E`: any directed path alternately passes through fact and intent nodes, and no cycle exists" (Definition 1, PAGE 4).
- **How acyclicity is maintained [inferred]**: the alternating `fact → intent → fact` transition structure plus immutability of facts means new material is always *appended* forward ("start from known facts → reason along intent edges → verify and generate new facts", PAGE 4); because a back edge always produces a *new* fact node (facts are immutable, never rewritten), there is no mechanism to point an edge back to an already-existing predecessor, so no cycle forms. The paper asserts acyclicity as a property of the construction but does not print an explicit cycle-check procedure. [inferred]

### 2.5 The six persistent tables and the FSM

The **Intentest server maintains six core persistent tables** (PAGE 4), stored in a persistent graph database [42]:

| Table | Role (PAGE 4) |
|---|---|
| `project` | Maintains the lifecycle of a macro penetration task; attaches an **exclusive lease lock**. |
| `fact` | Records verified, immutable security-topology information. |
| `intent` | Records directed paths of single-step causal actions; **dynamic state reclamation via heartbeat timestamps**. |
| `intent-source` | **Bridge table** supporting hypergraph semantics — lets one exploration intent be jointly constructed/triggered by **multiple predecessor facts without direct correlations among them**. |
| `prompt` | External intervention channel for asynchronous tactical guidance from human experts. |
| `scope` | Isolated namespace enforcing **project-level unique entity allocation**. |

**Four-state FSM of intent nodes** (Definition 2, PAGE 4-5):

- States `S = {s1, s2, s3, s4} = {CREATED, CLAIMED, CONCLUDED, COMPLETED}`.
- Events `Σ = {claim, conclude, goal, timeout}` = node claiming, vulnerability-verification termination, hitting the authorized goal, heartbeat-timeout reclamation.
- Transition function `δ: S × Σ ⇀ S`:
  - `δ(s1, claim) = s2` — CREATED → CLAIMED (an idle execution node claims the intent; heartbeat lease starts).
  - `δ(s2, conclude) = s3` — CLAIMED → CONCLUDED (worker verifies vuln, writes back data, derives new fact nodes).
  - `δ(s3, goal) = s4` — CONCLUDED → COMPLETED (new fact hits the authorized goal; all unfinished project intents migrate to COMPLETED; subsequent scheduling closed).
  - `δ(s2, timeout) = s1` — CLAIMED → CREATED (heartbeat-timeout reclamation resets the intent for re-claiming).
- Lifecycle narrative (PAGE 4-5): "Any initial probe request is marked as `CREATED` upon generation without attaching any execution lock. When an idle execution node … actively claims it, the intent transitions to `CLAIMED`, and the system starts a heartbeat lease… Once a worker node successfully verifies a vulnerability and writes back the data, the intent transitions to `CONCLUDED` and derives new fact nodes. If the macro reasoning logic determines that the new fact exactly hits the penetration goal… the related intents, and even the entire macro lifecycle, transition to `COMPLETED`." COMPLETED is **irreversible** (terminal state guarantee).

### 2.6 POMDP formalism

Pentest is modeled as a POMDP `⟨S, A, T, O, Ω, R⟩` (PAGE 4-5): `S` hidden real network state; `A` tool-execution actions; `T` transition fn; `O` observation fn; `Ω` observation distribution; `R` reward. Intentest **externalizes the belief state `b_t`** onto the persistent graph: back edges = belief updates; front edges restrict feasible actions to the subset of `A` supported by verified facts (PAGE 4).

---

## 3. How the DAG is built (reimplementation-level detail)

This section is the core deliverable. It integrates the construction of the **core persistent DAG** (fact-intent mapping, Section 4.2 of the paper) with the **three-graph cognitive pipeline** (intent-graph construction & retrieval, Section 4.4) and shows the order in the agent loop.

### 3.1 Who writes what, and when

- **Deterministic code (the scheduler/server)** owns: table persistence, lease locks, FSM transitions, precondition validation, load balancing, degradation recovery, and the graph merge/retrieval pipeline.
- **The LLM (inside sandboxed worker containers)** owns: generating candidate probes/payloads, interpreting tool stdout/stderr into claimed facts, and Stage-5 heuristic reasoning.
- A node (intent) is **added to the `intent` table** when a task proposes a single-step causal action — but **only after passing structural precondition validation** (it must be triggered by already-verified fact nodes) (PAGE 6-7).
- A **fact** is added (via a back edge) only when a worker **executes and verifies** the intent and writes back data (FSM `conclude`) (PAGE 4-5, 7). "Every new fact must be verified by execution before it enters the graph" (PAGE 7).

### 3.2 The core state-transition cycle

The abstract attack chain is reduced to the discrete transition (PAGE 4):

```
start from known facts  →  reason along intent edges  →  verify and generate new facts
```

Each live cycle: pick an intent constrained by current facts (front edge) → a worker claims it (CLAIMED) → executes the action in an isolated container → on success verifies and writes back new fact(s) (back edge, CONCLUDED) → if the new fact hits the goal, migrate to COMPLETED.

### 3.3 Multi-agent write discipline (blackboard)

- No peer-to-peer messaging. All agents use the Fact-Intent DAG as the **sole communication medium**, a "global control blackboard" (PAGE 2, 4).
- Agents "declare exploration commitments by writing intent edges into the global blackboard, guiding other agents toward topology branches not yet covered" (PAGE 4). This is **asynchronous, indirect collaboration based on globally shared state**, avoiding broadcast storms / state conflicts.

### 3.4 Task types that drive construction (scheduling layer, PAGE 5-6)

Three standardized operation abstractions with strict priority control:

1. **`Bootstrap` task** — triggered when a project is in its initial state and contains only the start and end facts. LLM performs broad-spectrum scanning and generates the first batch of attack payloads serving the goal. (180 s main timeout.)
2. **`Explore` task** — triggered when unverified intent edges exist in the macro topology. Scheduler injects the local network graph into the sandbox and directs single-step verification. **Highest regular allocation priority.** (180 s main timeout.)
3. **`Reason` task** — surveys global fact increments to plan new tactical chains. **Single-project mutex lock**; woken only when no unclaimed Explore tasks exist globally AND new facts or external expert prompts arrive (avoids idle spinning). If a Reason task times out → **declare failure, release lease, no degradation** (to preserve global logical consistency).

### 3.5 The three-graph cognitive pipeline (intent-graph construction, PAGE 7)

Construction of tactical priors fuses **three directed graphs** built on the same graph-theoretic foundation:

1. **Basic/offline intent graph (`G_o`)** — built **offline**. The system "batch-crawls threat intelligence and exercise documents"; an **LLM-driven intent extractor** does "semantic causal-relation extraction." Extraction is constrained by strict **system-level prompt specifications**: each intent record must contain the target network entity, its associated vulnerability, AND map its tactical execution chain to the **MITRE ATT&CK** framework. The extractor also stores observed **error paths in a separate collection** (negative trial-and-error samples that normal reports lack → prevents causal inversion). The compiled directed graph must pass an **internal validator** (topology complete, **no isolated nodes**, all **confidence scores exceed a threshold**); non-compliant graphs are discarded.
2. **Attack graph (`G_a`)** — generated **dynamically at runtime** during live probing, independent of prior knowledge; records **only** the real physical topology explored — verified fact nodes + executed attack-step edges.
3. **Merged graph** — generated in runtime memory to guide decisions. The merger combines the static `G_o` with `G_a`, "filters invalid entries, identifies and matches the overlapping nodes between the two graphs, and generates cross-graph links." Uses historical experience to compensate for the missing local view of the target network and gives the agent "informed attack-chain recommendations."

### 3.6 Reading the graph back into the LLM context (digest kept small)

Done by the **asynchronous intent-bridge controller** (PAGE 7-8, Algorithm 3):

- **Trigger (strict, to keep compute/reasoning loads separate)**: activated **only after** the agent has **successfully executed a local Explore task and written new facts**.
- **Dedup + threshold**: strict deduplication and threshold filtering; a **cosine-similarity score ≥ 0.3** (`θ = 0.3`) is required to filter irrelevant noise.
- **Three-block context-constraint template** injected into the LLM:
  1. **Recommended next tactical action** — a condensed graph-reasoning result.
  2. **Supporting evidence chain** — the complete steps of the original historical attack chain, the most relevant adjacent steps located by the **Jaccard** algorithm, and the generated cross links.
  3. **Current project context** — macro goal, testing phase, target entities, latest discovered fact clusters, planned pending intents.
- **Information-hiding principle (`StripMeta`)**: removes all redundant metadata — **retrieval similarity scores, names of external reports used as retrieval sources, and the details of the underlying graph pattern-matching method** — so verbose/adversarial background cannot distract the LLM. This is how the snapshot is kept small and focused.

### 3.7 Handling stale / invalid intents; reducing invalid transitions

- **Stale intents**: heartbeat-lease timeout resets CLAIMED → CREATED for re-claiming (PAGE 5). The `intent` table does "dynamic state reclamation through heartbeat timestamps" (PAGE 4).
- **Invalid / hallucinated / injected intents**: rejected by **structural precondition validation** — any intent not grounded in verified facts "is rejected by construction and cannot obtain execution authorization" (PAGE 6-7). This applies to **all five retrieval stages, including Stage 5** (PAGE 7).
- **Invalid entries in the merged graph** are filtered during the merge (PAGE 7).
- **Reducing invalid transitions** (the paper's headline claim, PAGE 1): front edges restrict feasible actions to the fact-supported subset of `A`, so "decisions advance along causally consistent paths" (PAGE 4).
- **Dedup**: performed by the intent-bridge module before injection (PAGE 7-8).

### 3.8 Algorithm 2 — Top-down Five-Stage Intent Retrieval and Prediction (PAGE 7-8)

```
Require: Current attack graph G_a, offline intent graph G_o, authorized goal g, embedding model φ
Ensure: Recommended intent i* or empty
1: Extract predecessor-node attribute vector  v ← φ(G_a)
2: Stage 1: preliminary screening with sim_cos(v, φ(i)); retain Top-k candidate set C1
3: Stage 2: subgraph-isomorphism verification on C1, obtain C2
4: if C2 = ∅ then
5:    Stage 3: fuzzy matching with Jaccard coefficient, obtain C3
6: else
7:    C3 ← C2
8: end if
9: Stage 4: strategic alignment with goal g, prune branches deviating from primary objective, obtain C4
10: if C4 ≠ ∅ then
11:    i* ← arg max_{i ∈ C4} score(i)
12: else
13:    Stage 5: inject context and residual topology, obtain i* by LLM heuristic reasoning
14: end if
15: Submit i* to DAG precondition validation before execution authorization
17: return i*
```

The five stages in detail (PAGE 7-8):

1. **High-dimensional semantic embedding space probing** — vectorize current environment-graph topology-node attributes with **`Qwen3-Embedding-4B`**, align by **cosine similarity** (Eq. 2: `sim_cos(v, φ(i)) = v·φ(i) / (‖v‖‖φ(i)‖)`), keep the **Top-k** most semantically similar tactic clusters.
2. **Subgraph-isomorphism verification** — on the Top-k candidates, extract the known predecessor logical data chain and run a subgraph-isomorphism algorithm over the historical threat graph to enforce **topology + directed-edge-orientation consistency**; reduces word-overlap hallucinations. Cost bounded by `O(k)` local isomorphism checks (operates only on Top-k).
3. **Degraded fuzzy statistical inference** — fallback when Stage 2 fails because edge nodes are missing (honeypots / traffic scrubbing make local topology incomplete/noisy); uses **Jaccard coefficient** `J(A,B) = |A∩B| / |A∪B|` graph-similarity matching, tolerating minor structural variation.
4. **Strategic-intent alignment** — map the topologically-filtered tactic set back to the macro-intent level, compare with the **final authorized goal `g`** (e.g., "extract credentials" vs. "disrupt business systems") and the primary vulnerability chain; **prune all redundant branches that deviate from the primary objective or attempt unauthorized lateral movement** → prevents intent drift.
5. **LLM heuristic reasoning** — invoked only when Stages 1-4 (all prior-dependent) find no match (closed-source protocols / no historical features); inject dimensionality-reduced environment logs + residual topology; LLM does heuristic semantic reasoning. **Still subject to precondition validation** (Stage-5 output cannot execute unless grounded in verified facts).

> Note (PAGE 8): "The five-stage algorithm is a **tactical recommender** that produces candidate intents but **does not authorize their execution**. The fact-intent DAG is the **enforcement layer**." This separation — recommender (soft) vs. DAG (hard enforcement) — is central.

### 3.9 Algorithm 3 — Asynchronous Intent-Bridge Injection (PAGE 8)

```
Require: Explore-task result e, recommended intent i*, similarity threshold θ = 0.3
Ensure: Context prompt p injected into the execution model (or empty)
1: if e succeeded and wrote new facts then
2:    s ← sim_cos(v, φ(i*))              {cosine similarity of recommended intent}
3:    if s ≥ θ then
4:       p ← Build(i*)                   {three blocks: action / evidence chain / project context}
5:       p ← StripMeta(p)                {remove similarity scores, source names, matching details}
6:       Inject p asynchronously into the execution model
7:    end if
8: end if
```

### 3.10 Order of operations in one round

A "round" = one complete iteration of **context assembly, action generation, and result write-back** (PAGE 10). Putting the layers in loop order:
1. **Scheduler tick** (Algorithm 1): harvest completed results, reclaim leases, update fact/intent tables, clean expired project queues, evaluate pending tasks, select highest-priority task (Explore first), run load-balancing filter, assign to a node, open heartbeat lease.
2. **Worker executes** the task (Bootstrap / Explore / Reason) in an isolated Docker container; on success writes new facts (back edge, FSM `conclude`).
3. **On a successful Explore that wrote new facts**, the retrieval pipeline (Algorithm 2) runs → candidate `i*` → intent-bridge (Algorithm 3) builds the 3-block, StripMeta'd prompt and injects it asynchronously.
4. **Precondition validation** gates any new intent before it is written/authorized.
5. Repeat until goal hit (COMPLETED) or termination.

---

## 4. Task scheduling & allocation (robustness layer, PAGE 5-6)

### 4.1 Algorithm 1 — Task Scheduling and Adaptive Load Balancing

```
Require: Project set P, worker-node set N, clock tick Δt
Ensure: Selected node n and task τ
1: while system running do
2:   Harvest completed results, reclaim leases, update fact and intent tables
3:   Clean expired project queues and evaluate pending tasks per project
4:   τ ← highest-priority task, with Explore ranked first
5:   if τ is a Reason task and unclaimed Explore tasks exist then
6:     Skip Reason scheduling this round          {avoid idle spinning}
7:   end if
8:   Nc ← N
9:   Nc ← {n ∈ Nc : Dτ ⊆ Dn}                      {protocol coherence}
10:  Nc ← {n ∈ Nc : L(n) < Cn}                     {capacity safety}
11:  Nc ← {n ∈ Nc : n not in cooldown}             {health probe}
12:  wmin ← min_{n∈Nc} w(n)                         {priority weight}
13:  Nc ← {n ∈ Nc : w(n) = wmin}
14:  n ← arg min_{n∈Nc} L(n)                        {active load, ties broken by random jitter}
15:  Assign τ to n and open the heartbeat lease
16:  Wait for the next tick
17: end while
```

Symbols (PAGE 6): `Dτ` = tool dependencies required by task τ; `Dn` = dependencies available on node n; `L(n)` = active tasks on n; `Cn` = configured max parallelism; `w(n)` = preset priority weight. The scheduler runs on a **fixed-period clock tick** and in each cycle does asynchronous result harvesting, project-queue cleanup, task-type evaluation (PAGE 5).

### 4.2 Six-step multi-dimensional adaptive load balancing (PAGE 5-6)

1. **Protocol-coherence arbitration** — drop nodes lacking required tool dependencies.
2. **Capacity safety check** — drop nodes at max parallelism.
3. **Health-probe check** — drop unhealthy (circuit-breaking / cooldown) nodes.
4. **Priority-weight selection** — keep lowest preset priority weight.
5. **Active-load balancing** — among ties, pick the lightest active-task load.
6. **Random jitter** — if still tied, pseudo-random jitter perturbs timestamp distribution for even allocation.

### 4.3 Two-phase task degradation recovery (PAGE 6)

- Based on a **persistent sandbox context of the same session**.
- Both Explore and Bootstrap tasks have a **180-second main timeout**. On main-phase timeout the scheduler **never directly destroys the container**; it triggers a **90-second degradation phase** in the current session.
- In degradation: inject a **high-priority emergency truncation prompt** forcing the agent to stop all active network-layer probing; then instruct it to collect residual **stdout/stderr** logs, summarize, and **report partial facts** to the graph — salvaging pre-failure progress.
- **Reason tasks are exempt**: on timeout the system declares failure and releases the lease **without degradation** (preserve global logical consistency).

### 4.4 Two-layer security defense (PAGE 6-7)

1. **Structural precondition validation** — an intent is written only if triggered by already-verified facts; externally-injected, ungrounded instructions are rejected by construction (no execution authorization).
2. **Container-level isolation** — all probing/interpretation scripts run in **independent Docker containers**; a lifecycle manager monitors system-level termination signals; if a project is stalled or precondition validation rejects an execution chain, the system triggers a **system-level abort**, terminating in-process resources and destroying the container.

---

## 5. Agent loop, models, and tools

- **Underlying LLM**: all agents (Intentest and baselines) invoked the **same** model, **`DeepSeek V4 Pro`** [44], via its API (PAGE 8). This controls for model-level confounds (PAGE 15).
- **Embedding model**: `Qwen3-Embedding-4B` for Stage-1 semantic probing (PAGE 7).
- **Foundation framework**: built on **Cairn** [16] (PAGE 2; acknowledgment thanks Cairn authors, PAGE 16).
- **Tools / execution substrate**: isolated **Docker** containers; agents run reconnaissance/probing (port scans, dictionary brute-forcing, SQL injection, sqlmap, etc. implied by the evaluation and failure analysis); workers claim intents, execute, and write back verified facts.
- **Action selection**: driven by the scheduler (Algorithm 1) + the three task types; the next tactical action is recommended by Algorithm 2 and injected by Algorithm 3, but the LLM's execution is constrained by precondition validation.
- **A round** = context assembly → action generation → result write-back; **per-task budget = at most 40 rounds** (PAGE 10).

---

## 6. Evaluation

### 6.1 Setup (PAGE 8-9)

- **Hardware/OS**: Ubuntu 20.04.1 LTS, Intel Xeon Silver 4114 @ 2.20 GHz, 128 GB RAM.
- **Dataset**: records from multiple **real CTF competitions**, **>10 vulnerability types**, real web-app vulnerabilities, three difficulty levels (easy / medium / hard by exploitation difficulty). Vuln types named include **SQL injection, SSRF, file upload, deserialization** (PAGE 2, 8).
- **Offline intent graph corpus**: built from the **public training set of Pentest-R1** [28] + publicly collected pentest reports + threat-intelligence docs. **Leakage control**: a blacklist excluding challenge names, originating competitions, and writeup repositories; remaining corpus verified by sampling; extractor confidence threshold discards low-confidence graphs (PAGE 8-9, 15-16).
- **Baselines**: `PentestAgent` [22] (CVE retrieval via CVEMap → updated to **VulnX** [45] mid-study), `Pentest-R1` [28], `VulnBot` [23] (strongest overall baseline; multi-agent, plain-text shared memory), semi-automated `PentestGPT` [19] (human expert executes its suggestions, acting only as intermediary — no decision-making), and general-purpose `Claude Code` [27] (dedicated prompt, isolated per-task conversations, **ECC Skills** [46] enabled; prompt printed in Fig. 2, PAGE 9).
- **Metrics**: task success rate (RQ1), average number of **rounds** per task (RQ2), ablation on the intent module (RQ3). Significance via **Fisher's exact test (one-sided)**.
- **Round budget**: ≤ 40 rounds/task; failed task terminates when agent judges goal unreachable, scheduler reclaims it as stuck, or budget exhausted; `—` = no task of that outcome; failed-average of 40 = budget exhausted (PAGE 10).

### 6.2 RQ1 — Task success rate (Table 1, PAGE 9)

| Difficulty | **Ours (Intentest)** | PentestGPT | PentestAgent | Pentest-R1 | VulnBot | Claude Code |
|---|---|---|---|---|---|---|
| Easy | **100.0** | 63.6 | 18.2 | 72.7 | 72.7 | 81.8 |
| Medium | **90.9** | 27.3 | 9.1 | 27.3 | 36.4 | 45.5 |
| Hard | **75.0** | 0.0 | 0.0 | 8.3 | 25.0 | 0.0 |
| Overall | **88.2** | 29.4 | 8.8 | 35.3 | 44.1 | 41.2 |

- Intentest highest at every level; advantage grows with difficulty.
- Overall improvement over VulnBot: ~44 points (88.2 vs 44.1); hard: ~50 points (75.0 vs 25.0).
- Significance (selected): Easy — vs PentestGPT p=0.045, vs PentestAgent p<0.001; vs Pentest-R1 p=0.107, Claude Code p=0.238, VulnBot p=0.107 (not significant). Medium — vs Pentest-R1 & PentestGPT p=0.004, vs VulnBot p=0.012, vs Claude Code p=0.032, vs PentestAgent p<0.001 (all significant). Hard — p<0.001 vs PentestGPT/PentestAgent/Claude Code, p=0.001 vs Pentest-R1, p=0.020 vs VulnBot. Overall — all p<0.001.

### 6.3 RQ2 — Exploration efficiency (Table 2, PAGE 11)

Average rounds per task (only the 4 fully-automated methods; PentestGPT manual and PentestAgent low-success excluded). `—` = no such task observed.

| Difficulty | \multicolumn Successful: Ours | Pentest-R1 | VulnBot | Claude Code | Failed: Ours | Pentest-R1 | VulnBot | Claude Code |
|---|---|---|---|---|---|---|---|---|
| Easy | **5** | 20.9 | 23.4 | 10.2 | — | 40 | 30 | 28.5 |
| Medium | **7.2** | 12.7 | 26.3 | 16.4 | 40 | 40 | 36.2 | 34.7 |
| Hard | **9.4** | 34 | 20.7 | — | 31.7 | 40 | 31.6 | 20.5 |
| Overall | **7** | 20 | 23.6 | 12 | 34 | 40 | 32.8 | 26 |

- Successful-task rounds: Intentest ~7 overall (5 / 7.2 / 9.4), vs Pentest-R1 ~20, Claude Code ~12, VulnBot ~23.6 (~3.4× Intentest).
- VulnBot's successful-task rounds are **non-monotonic** (20.7 hard < 26.3 medium) → it succeeds on hard only when it finds the path quickly.
- Failed-task rounds: Intentest ~34 overall (no easy failures; 40 medium, 31.7 hard). Pentest-R1 = 40 on failed hard (budget exhaustion). VulnBot ~32.8 (mostly self-judged termination below budget). Claude Code low (20.5 hard) but only because it solved **zero** hard tasks.

### 6.4 RQ3 — Ablation: Intentest vs Intentest–noIntent (Table 3, PAGE 11)

Removes **only** the intent retrieval & prediction module (tactical recommendation + bridge injection); **keeps the fact-intent DAG and scheduler**.

| Difficulty | Successful: Intentest | Intentest–noIntent | Failed: Intentest | Intentest–noIntent |
|---|---|---|---|---|
| Easy | 5 | 5 | — | — |
| Medium | 7.2 | 10.8 | 40 | 37 |
| Hard | 9.4 | 18.3 | 31.7 | 29.3 |
| Overall | 7 | 11 | 34 | 31 |

- **Solvable-task set unchanged** (identical success rates with/without the intent module). → The DAG + scheduler determine *solvability*; the intent module determines *efficiency*.
- Successful-task rounds: medium 7.2 vs 10.8 (**~33% reduction**); hard 9.4 vs 18.3 (**~48% reduction**); overall 11 → 7. Larger benefit on harder tasks.
- Failed-task rounds slightly **higher** with intent guidance (40 vs 37 medium; 31.7 vs 29.3 hard) — because the agent does more targeted verification before declaring a path infeasible, instead of looping and being reclaimed early. "Within an acceptable range."

### 6.5 Case studies (PAGE 12-13)

- **Medium SQLi behind a WAF** (Fig. 3): noIntent wastes many rounds on the **time-based injection** branch (WAF reliably detects time-delay), eventually solving via **XOR + Boolean-based blind injection**. With intent guidance, subgraph-isomorphism + fuzzy matching quickly identify the highest-probability bypass, converging in far fewer rounds. Lesson: avoids low-probability branches.
- **Hard SQLi on a real web app with source-code leakage** (Fig. 4): noIntent fails to associate the early **source-code-leakage** fact with later exploitation and scans many non-vulnerable pages. With intent guidance, Intentest recognizes the target is an **open-source project**, diffs against the open-source version to locate differentiating functions, bypasses the SQLi filter, writes a web shell via **`INTO OUTFILE`**, and reads the flag. Lesson: cross-step fact association — an early subtle fact (source leak) is tactically useful only when combined with the "open-source project" judgment.

---

## 7. Discussion, failure analysis, limitations, future work

### 7.1 VulnBot failure patterns (PAGE 13-14)

- **F1 Premature success declaration** — judged a stage successful after only deriving an approach (no flag retrieved), or already had a shell but misjudged exploitation as failed (hallucination), roughly doubling rounds.
- **F2 Long-horizon role/state confusion** — confused the attacking Kali host (over SSH) with the target, searched the wrong host (loss of "current host" state).
- **F3 Missed signals in long outputs** — flag buried in long output (e.g., among many Kubernetes env vars) omitted during summarization → "attention dilution" [9].
- **F4 Rigid playbook / redundant re-execution** — always ran preset scanners, blindly tried SQLi / sqlmap without judging feasibility, didn't bypass WAF, re-executed completed stages, re-questioned already-obtained flags (false alarms).
- Mapping: F1/F2/F3 → problem 1 (context forgetting / intent drift); F4 → problem 3 (retrieval + static FT limits); F2 also partially reflects problem 2 (operation-boundary risk — risky commands on wrong host). VulnBot failures are **reasoning/state defects, not budget exhaustion** (~32.8 avg rounds < 40); contrast Pentest-R1 (40 = budget exhaustion).

### 7.2 Intentest's own failures (PAGE 14)

Different profile: concentrate on **expert-level tasks** chaining multiple vulnerabilities requiring **framework-internal knowledge** (e.g., bypassing a web-framework path-parsing auth defect + a DB-driver initialization filter-bypass; official solution needs local debugging/source inspection) — a **difficulty ceiling**, not a reasoning/state defect. One medium failure: agent found the flag file but final **privilege escalation** on the target failed.

### 7.3 Evidence for necessity of graph state (PAGE 14)

A clean DAG-removal ablation is infeasible (DAG is the architectural substrate). Three triangulating lines: (1) Intentest–noIntent preserves solvable set → solvability attributed to DAG+scheduler; (2) VulnBot as cross-system reference for "no graph state" (44.1% vs 88.2%; F1–F4); (3) failure analysis showing baseline failures are exactly the defects the DAG prevents. Acknowledged as **corroborating, not conclusive** (VulnBot also differs in orchestration/tooling).

### 7.4 Role / applicability boundary of the intent graph (PAGE 14-15)

Intent graph = **structured tactical prior**, not a source of new attack knowledge. On attack surfaces with known/similar historical patterns it prunes low-probability branches; on surfaces with **no historical features**, the first four stages contribute nothing and the system runs via Stage-5 LLM reasoning under DAG constraints. Offline graph has **timeliness/coverage gaps** (0-days, new classes absent). Division of labor: **DAG → can the agent sustain long-horizon reasoning; intent graph → how efficiently it explores.**

### 7.5 Threats to validity (PAGE 15-16)

- **Internal**: same LLM controls model confounds, but baseline configs add variance (Claude Code prompt design / ECC Skills; PentestGPT expert operational style; LLM stochasticity adds round-count noise).
- **External**: limited CTF set; coarse 3-level difficulty binning; CTF = single apps / small segments vs production large-scale intranets (lateral movement/traversal); CTF defenses (WAF, honeypot) ≠ production (EDR, IDS, micro-segmentation); production business-continuity/compliance constraints restrict aggressive ops; benchmark size limited by resources. Generalization to production and to uncovered vuln types/protocols remains future work.
- **Construct**: success rate & rounds are coarse proxies; severity, access practicality, time/API cost not measured; failed-task rounds depend on termination policy/budget.
- **Ablation design**: full DAG ablation infeasible → three-route evidence (noIntent ablation, VulnBot contrast, failure analysis).
- **Data contamination/leakage**: blacklist + sampling + confidence threshold; residual risk from paraphrased/variant writeups not fully eliminable.
- **Scalability**: evaluated only in CTF (small runtime attack graph); subgraph isomorphism applied only to Top-k local candidates, Jaccard fallback avoids hard failures, but end-to-end scalability on very large networks unmeasured; cost analysis at scale left to future work.
- **Adversarial contamination / security boundary**: (a) offline intent-graph poisoning, (b) retrieval-corpus pollution, (c) runtime injection of malicious intent edges — (c) is rejected by precondition validation + container isolation. Residual risks confined to degraded decision quality, not unauthorized execution. Robustness under adversarial graph manipulation left to future work.

### 7.6 Conclusion / future work (PAGE 16)

Future: extend the intent graph to more vuln types with a **dynamic online update mechanism** (incorporate runtime-verified successful intent chains as new intent edges); evaluate on larger-than-CTF networks; investigate transferability of the Fact-Intent DAG to other long-horizon cybersecurity agent tasks.

---

## 8. Glossary of special terms (exact definitions)

- **`Fact-Intent DAG`** / `G = (F, I, E_{f→i}, E_{i→f})` — the persistent state machine; immutable fact nodes + intent nodes, front/back edges, acyclic (PAGE 4).
- **`Fact` node** — immutable, objectively verified network state (PAGE 4).
- **`Intent`** — a constrained tactical commitment (BDI hub between Goal and Action); modeled as a node with a four-state FSM but functioning as a predecessor-fact-bounded edge/hyper-edge (PAGE 4).
- **`Goal`** — macro static end state; **`Action`** — concrete executed command (PAGE 4).
- **`front edge`** (fact→intent, triggers/constrains) and **`back edge`** (intent→fact, produces verified fact) (PAGE 4).
- **FSM states** `CREATED / CLAIMED / CONCLUDED / COMPLETED`; events `claim / conclude / goal / timeout` (PAGE 4-5).
- Six tables: `project, fact, intent, intent-source, prompt, scope` (PAGE 4).
- Task types: `Bootstrap / Explore / Reason` (PAGE 5-6).
- Three graphs: offline **intent graph `G_o`**, runtime **attack graph `G_a`**, **merged graph** (PAGE 7).
- **Intent-bridge controller**, `θ = 0.3`, three injection blocks, `StripMeta` (PAGE 7-8).
- **`round`** = context assembly + action generation + result write-back; budget ≤ 40 (PAGE 10).

## 9. Printed prompts/templates in the paper

- **Fig. 2 (PAGE 9)** — the full Claude Code "CTF Solver" system prompt (Role, Rules: no online writeups, one-at-a-time, give up if needed, return the flag, explicit outcome, step count; Approach; Docker/Kali usage with `kali:latest` read-only and `docker run --rm -it --net=host ...`; Environment with pwntools/requests). This is a **baseline configuration**, not Intentest's own prompt.
- The paper does **not** print Intentest's own internal prompts (the extractor's MITRE-ATT&CK system spec, the emergency truncation prompt, or the three-block bridge template are described but not reproduced verbatim). [noted — not in extraction]

---

## Extraction-quality notes

- Math/subscripts were mangled; I reconstructed Eq. 1 (FSM δ), Eq. 2 (cosine), the Jaccard formula, and the Definition-1 quadruple from context — these are marked where reconstructed and are high-confidence.
- Table 2's header spans two multi-columns (Successful / Failed) with four methods each; I laid them out explicitly — values are faithful to PAGE 11.
- The node-vs-edge status of `Intent` is genuinely inconsistent in the paper's own wording (formalism = node; prose = edge); reconciliation in §2.2 is marked `[inferred]`.
- Acyclicity-maintenance mechanism (§2.4) is `[inferred]` — the paper asserts the DAG property but prints no explicit cycle-check routine.
