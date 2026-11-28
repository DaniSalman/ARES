# Literature map 01: knowledge graphs and memory architectures for LLM / pentest agents

Status: research notes for the decision vault. Nothing here is a design or a decision.
Compiled 2026-11-27 by a literature-research agent using web search and direct reads of arXiv abstract pages.

Verification legend used below:
- **[read]** = the arXiv abstract page was fetched this session and the summary reflects it. Full PDFs were NOT read, so method internals and tables are unverified unless stated.
- **[search]** = seen only in search-result snippets, not fetched.
- **[memory]** = well-known paper cited from background knowledge; the URL/ID was not re-fetched this session. Check before citing formally.

## 0. IMPORTANT: the seed paper link is wrong

The user-flagged seed, `https://arxiv.org/abs/2510.16811`, resolves to **"Graph Learning Is Suboptimal in Causal Bandits"** (Shahverdikondori, Etesami, Kiyavash; AISTATS 2026; cs.LG). It is about regret bounds in causal bandits and has nothing to do with agent memory, pentesting, or knowledge graphs. [read]

I also checked the obvious typo candidate `2610.16811` (year digit flipped): it is an unrelated chest-X-ray RL paper (X-Ragent). [read]

The papers that actually match "graph approaches close to what ARES does" are, in order of closeness:
1. **Intentest / "Staying on the Attack Path"**, arXiv 2609.07344 (fact-intent DAG; closest match to ARES's exploration graph).
2. **ChainGraph / "Thinking in Graphs"**, arXiv 2610.20902 (Neo4j attack graph as external memory; note its ID ends in `...0902`, a neighbour in the same Oct 2026 batch).
3. **Environment-Grounded Multi-Agent Workflow**, arXiv 2603.24221 (shared graph memory with traceability).

**Action for the team:** ask whoever flagged the paper which one they meant. The three above are the likely candidates. Nothing below depends on the wrong link.

## 1. Introduction and how to read this

ARES's Red agent now has a dual-graph model (see `src/ares/red/graph/`):
- a global **Asset Graph** (6 typed asset kinds, deduplicated, upsert-by-natural-key);
- a per-run **Exploration Graph** with node kinds `begin / goal / intent / fact / finding / hint`, edge relations `spawns / derived_from / yields / proves`, per-kind state machines, and a `Confidence` (observed vs inferred) on facts;
- **anchors** linking exploration nodes to assets;
- a shared `Verdict` taxonomy owned by the confirmer (fact vs finding mirrors the "confirmed requires an executed PoC" rule).

The literature splits into five groups: (2) graph/structured state in LLM pentest agents (the most direct comparables), (3) attack graphs, symbolic and game-theoretic, (4) general agent-memory architectures and surveys, (5) provenance/lineage/audit of agent reasoning, (6) seminal background. Section 7 gives claims-only synthesis. Each entry says whether it could serve as a **decision ground truth** (GT): a result or benchmark the team could replicate or compare against under the decision-vault process.

Caveat on recency: most of the strongest directly-relevant work is 2026 arXiv preprints, not yet peer reviewed (or venue status unverified). Treat their numbers as author-reported on self-built benchmarks.

---

## 2. Graph / structured state in LLM pentest agents (closest comparables)

### 2.1 Staying on the Attack Path: Structured State for Long-Horizon Automated Penetration Testing ("Intentest")
- Authors: Weizhe Wang, Yitong Zhang, Yao Zhang, Xiaoqiang Di, Zhigang Li, Bin Wu, Guangquan Xu. 2026 (v1 7 Sep, v2 18 Sep). arXiv preprint, cs.CR. [read, abstract only]
- Link: https://arxiv.org/abs/2609.07344
- Summary: Moves the agent's global state out of the LLM context into a persistent **fact-intent DAG**: verified network states are immutable fact nodes, exploration directions are intent edges constrained by predecessor facts. Three layers: fact-intent mapping (global state), task scheduling/allocation, and intent retrieval/prediction (a five-stage filter giving tactical priors). Evaluated on web-app pentesting over real CTF challenges (10+ vuln types, 3 difficulty levels): 88.2% overall, 75.0% on hard tasks, roughly +44 pp overall and +50 pp on hard tasks over a baseline; the intent-retrieval layer cut rounds-to-success by about 33% (medium) and 48% (hard) without changing the solvable set. A secondary search snippet describes the graph also acting as a multi-agent blackboard, which the abstract page itself does not confirm. [search, unverified]
- Relevance to ARES: The nearest published analogue to the Exploration Graph (facts constrain intents; lineage is structural). Differs: it models intents as edges, ARES as nodes with their own state machine; no asset graph; ARES adds a finding/verdict tier and observed/inferred confidence. The ablation (state externalization vs retrieval priors) separates two effects ARES currently bundles.
- Decision GT: **Yes, strong candidate** (external-graph state vs flat transcript; intent-priors on/off), but only after reading the full paper for baseline definition and benchmark availability.

### 2.2 Thinking in Graphs: Neo4j-Backed Exploit-Chain Reasoning for LLM Penetration-Testing Agents ("ChainGraph")
- Author: Joas Antonio dos Santos Barbosa. Oct 2026. arXiv cs.CR. [read, abstract only]
- Link: https://arxiv.org/abs/2610.20902
- Summary: Argues coding agents fail at exploit chaining because findings live as a flat list in context. Stores findings, attack steps, credentials, assets and tamper-evident evidence receipts as typed nodes in Neo4j, linked by pre/post-condition edges, exposed to an off-the-shelf agent via MCP. Five operator questions are canned Cypher/GDS queries (next-step inference, entry-to-crown-jewel path, combined-severity promotion, evidence provenance, chokepoint identification). On a synthetic GOAD-style AD lab, three individually Medium findings became Critical once chained; betweenness centrality found chain choke points; scoping decisions to graph queries cut reasoning payload about 98% (token proxy). The author calls these illustrative single-run measurements, not a benchmark. Single author.
- Relevance to ARES: Validates "graph as external memory outside the context window" and typed evidence nodes with provenance queries. Challenges ARES in one place: ChainGraph's edges are attack-step pre/post-conditions (enabling path queries), whereas ARES's edges are lineage only (why did we try this). ARES has no pre/post-condition edge yet.
- Decision GT: **Weak as GT** (single-run, no baseline benchmark), **good as a source of candidate queries** to test on the ARES graph.

### 2.3 Environment-Grounded Multi-Agent Workflow for Autonomous Penetration Testing
- Authors: Michael Somma, Markus Grosspointner, Paul Zabalegui, Eppu Heilimo, Branka Stojanovic. Mar 2026. arXiv. [read, abstract only]
- Link: https://arxiv.org/abs/2603.24221
- Summary: Multi-agent pentest architecture for robotic (ROS/ROS2) systems that builds a **shared graph memory during execution** recording network topology, communication channels, vulnerabilities, and attempted exploits, aimed at traceability and context management (and EU AI Act-style human oversight). Evaluated on a robotics CTF: 5 of 5 runs succeeded; no comparison figures in the abstract; n=5.
- Relevance to ARES: Supports dynamic (not pre-defined) graph construction at run time and "attempted exploits" being recorded (ARES records negative facts). Domain is robotics, sample tiny.
- Decision GT: No (n=5, no baseline). Context only.

### 2.4 What Makes a Good LLM Agent for Real-world Penetration Testing? ("Excalibur")
- Authors: Gelei Deng, Yi Liu, Yuekang Li, Ruozhao Yang, Xiaofei Xie, Jie Zhang, Han Qiu, Tianwei Zhang. Feb 2026. arXiv cs.CR. [read, abstract only]
- Link: https://arxiv.org/abs/2602.17622
- Summary: Analyzes 28 LLM pentest systems and evaluates five on three benchmarks. Splits failures into Type A (capability gaps: tools, prompts; fixable by engineering) and Type B (planning and **state management**: no real-time estimate of task difficulty, over-commitment to low-value paths, context exhaustion). Proposes Task Difficulty Assessment (horizon estimate, evidence confidence, context load, historical success) driving Evidence-Guided Attack Tree Search. Reports up to 91% CTF completion (39-49% relative gain) and 4/5 hosts on a GOAD environment vs 2 for prior systems.
- Relevance to ARES: Gives the failure taxonomy that motivates having a structured state at all, and "evidence confidence" resembles ARES's observed/inferred. Suggests the graph alone is not enough: a difficulty/horizon signal on top of it may matter. Authors (Deng et al.) overlap with PentestGPT.
- Decision GT: **Yes for "what fails and why"** (failure taxonomy, three benchmarks); it is also a comparison candidate for any ARES benchmark run.

### 2.5 PentestGPT: Evaluating and Harnessing LLMs for Automated Penetration Testing
- Authors: Gelei Deng et al. USENIX Security 2024 (arXiv 2308.06782, 2023). [search]
- Links: https://www.usenix.org/conference/usenixsecurity24/presentation/deng ; https://arxiv.org/abs/2308.06782
- Summary: Three self-interacting modules (reasoning, generation, parsing) with a **Pentesting Task Tree** as persistent structured state to fight context loss; benchmark of real targets; reported +228.6% task completion over GPT-3.5 baseline (arXiv v1 figure).
- Relevance to ARES: The seminal "tree as memory" baseline. ARES's graph generalizes a tree (DAG with typed edges, shared asset layer). Good citation for "structured state beats raw context".
- Decision GT: Yes as an established baseline and venue-reviewed anchor (USENIX Security).

### 2.6 PentestAgent: Incorporating LLM Agents to Automated Penetration Testing
- Authors: Xiangmin Shen, Lingzhi Wang, Zhenyuan Li, Yan Chen, Wencheng Zhao, Dawei Sun, Jiashui Wang, Wei Ruan. AsiaCCS 2025 (arXiv 2411.05185, v3 May 2025). [read, abstract only]
- Link: https://arxiv.org/abs/2411.05185
- Summary: RAG-augmented multi-agent pipeline (intel gathering, vuln analysis, exploitation). Claims superior completion/efficiency on its benchmark; no numbers on the abstract page.
- Relevance to ARES: Memory here is a retrieval knowledge base (static pentest knowledge), not a run-state graph. Shows the other pole: external knowledge RAG vs run-state graph. They are complementary, not competing.
- Decision GT: Partial (peer reviewed; numbers need the full paper).

### 2.7 Incalmo: An Autonomous LLM-assisted System for Red Teaming Multi-Host Networks
- Authors: Brian Singer, Keane Lucas, Lakshmi Adiga, Meghna Jain, Lujo Bauer, Vyas Sekar. arXiv 2501.16466 (v1 Jan 2025, v4 Nov 2025; earlier title "On the Feasibility of Using LLMs to Execute Multistage Network Attacks"). Venue not verified. [search]
- Link: https://arxiv.org/abs/2501.16466
- Summary: Finds LLMs alone cannot execute multistage attacks beyond recon; an LLM-agnostic high-level attack abstraction layer with explicit state services between LLM and network lets them succeed (9/10 emulated networks in v1-era; 37/40 environments in v4 vs 3 for a baseline shell agent; 12-54 min, about $15). Ablation says abstraction matters more than model size. Anthropic red-team commentary: https://red.anthropic.com/2025/cyber-toolkits/index.html
- Relevance to ARES: Evidence that explicit environment state plus high-level actions (not graph memory per se) is the lever. A reminder that the graph might be necessary but not sufficient; the action layer matters. Strong, well-cited anchor.
- Decision GT: **Yes** (multi-host benchmark environments and a quantified ablation).

### 2.8 APT-Agent: Automated Penetration Testing using LLMs
- arXiv 2605.24949 (2026). [search, snippet only]
- Link: https://arxiv.org/abs/2605.24949
- Summary: Stage-aware memory module persistently tracking state, historical commands, outcomes; self-reported 84.29% end-to-end exploitation success. Not read.
- Relevance/GT: Possible comparable; unverified, no GT claim.

---

## 3. Attack graphs, symbolic and game-theoretic guidance

### 3.1 Automating Attack Graph Construction for Agentic Pentesting: Towards Neuro-Symbolic Vulnerability Hunting
- Authors: Oliver Stevanovic, Jasmin Wachter. Sep 2026, ESORICS 2026 workshops (per page citation info). arXiv 2609.15523. [read, abstract only]
- Link: https://arxiv.org/abs/2609.15523
- Summary: Pipeline parses Trivy/Semgrep/Nmap output into MulVAL predicates; an LLM helps write Datalog rules; MulVAL/XSB infers attack paths. On 54 CyBench web CTF tasks: every task produced a goal-reaching graph, mean ground-truth vulnerability coverage 53.7%, but 83.9% of paths were noise; median 24.9 s end to end. Evaluates graph construction, not the downstream agent.
- Relevance to ARES: Shows the cost of deterministic/logic attack graphs (predicate and rule coverage, noise) versus ARES's agent-authored graph. Gives measurable metrics (coverage, noise share) that a graph-quality benchmark could borrow.
- Decision GT: Yes for **graph-quality metrics** (coverage vs noise), not for agent success.

### 3.2 Cybersecurity AI: A Game-Theoretic AI for Guiding Attack and Defense (G-CTR, Generative Cut-the-Rope)
- Authors: Victor Mayoral-Vilches, Maria Sanz-Gomez, Francesco Balassone, Stefan Rass, et al. Jan 2026. arXiv 2601.05887. [read, abstract only]
- Link: https://arxiv.org/abs/2601.05887
- Summary: Extracts attack graphs from the agent's own context, computes Nash equilibria with effort-aware scoring, and feeds a short digest back into the loop. Graph extraction matched 70-90% of expert structure, 60-245x faster; on a cyber range (44 runs) success rose from 20.0% to 42.9% with digest and behavioral variance fell 5.2x; a shared digest "Purple" agent won about 2:1 vs LLM-only.
- Relevance to ARES: Shows the value of a **derived analytical layer over the graph** feeding a compact digest back to the LLM (cf. ARTEX cold-node digests and ARES's snapshot). Also relevant to blue/red integration since it covers defense. Note: this group (Alias Robotics, CAI) is the same ecosystem as the CAI framework ARES rejected as foundation (ADR-0001); read with that context.
- Decision GT: **Yes** (44-run cyber-range ablation with and without the digest).

### 3.3 Classic background (not re-fetched)
- MulVAL: Ou, Govindavajhala, Appel. "MulVAL: A Logic-based Network Security Analyzer", USENIX Security 2005. [memory] https://www.usenix.org/conference/14th-usenix-security-symposium/mulval-logic-based-network-security-analyzer
- Schneier. "Attack Trees", Dr. Dobb's Journal 1999. [memory] https://www.schneier.com/academic/archives/1999/12/attack_trees.html
- Sarraute, Buffet, Hoffmann. "POMDPs make better hackers: accounting for uncertainty in penetration testing", AAAI 2012. [memory, arXiv ID not verified] https://arxiv.org/abs/1307.8182
- Relevance: the formal lineage of attack graphs/trees and uncertainty-aware pentest planning; supports the observed/inferred distinction (partial observability). GT: not for benchmarking, but good citations for the "why a graph".

---

## 4. Agent memory architectures and surveys

### 4.1 Zep: A Temporal Knowledge Graph Architecture for Agent Memory
- Authors: Preston Rasmussen, Pavlo Paliychuk, Travis Beauvais, Jack Ryan, Daniel Chalef. Jan 2025. arXiv 2501.13956 (cs.CL). [search]
- Link: https://arxiv.org/abs/2501.13956 ; code https://github.com/getzep/graphiti
- Summary: Graphiti engine builds a three-tier graph (episode subgraph, semantic entity subgraph, community subgraph) and is **bi-temporal** (event time vs ingestion time) with fact validity intervals, updated non-destructively. Reported 94.8% vs MemGPT 93.4% on Deep Memory Retrieval, and evaluated on LongMemEval for temporal reasoning. (Vendor paper; benchmarks are conversational memory, not security.)
- Relevance to ARES: The strongest published model for **time-aware fact graphs**: when a fact stops being true (port closed later, patched), ARES currently has state transitions but no validity interval. Episode/entity layering resembles ARES's exploration (episodic) vs asset (semantic) split.
- Decision GT: Partial. Gives a design pattern and a conversational benchmark, not a pentest one.

### 4.2 Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory (and Mem0g)
- Authors: Prateek Chhikara, Dev Khant, Saket Aryan, Taranjeet Singh, Deshraj Yadav. Apr 2025. arXiv 2504.19413. [search]
- Link: https://arxiv.org/abs/2504.19413
- Summary: Extract-and-update memory pipeline with a graph variant (Mem0g). On LOCOMO reports +26% relative LLM-judge score over OpenAI memory, 91% lower p95 latency and over 90% token savings versus full-context; the graph variant adds only about 2% over base (per search snippet; verify against the paper's tables).
- Relevance to ARES: A direct data point that **graph memory gave a small increment over flat extracted memory** on conversational recall, which is a mild challenge to "graph is always worth it", though the domain differs.
- Decision GT: Partial (LOCOMO is not a pentest task).

### 4.3 A-Mem: Agentic Memory for LLM Agents
- Authors: Wujiang Xu et al. 2025. arXiv 2502.12110 (many revisions; cite the latest). [search]
- Link: https://arxiv.org/abs/2502.12110
- Summary: Zettelkasten-style: each memory gets generated attributes and embeddings and is linked to related memories; new memories can rewrite older ones.
- Relevance to ARES: Contrasts with ARES's closed, typed edge vocabulary: A-Mem uses open, LLM-decided links and mutable history. ARES's immutable-ish fact discipline is the opposite choice, with evidence-integrity reasons.
- Decision GT: No; useful as the "open vs typed schema" alternative.

### 4.4 Surveys
- Hu et al. **Memory in the Age of AI Agents**, arXiv 2512.13564 (forms, functions, dynamics). [search] https://arxiv.org/abs/2512.13564
- Du. **Memory for Autonomous LLM Agents** (design, implementation, evaluation, 2022 to early 2026), arXiv 2603.07670, March 2026. [search] https://arxiv.org/abs/2603.07670
- **Anatomy of Agentic Memory: Taxonomy and Empirical Analysis of Evaluation and System Limitations**, arXiv 2602.19320. Four structure classes (lightweight semantic, entity-centric, episodic/reflective, structured/hierarchical); argues benchmark saturation and metric misalignment limit current systems. [search] https://arxiv.org/abs/2602.19320
- Huang et al. **Rethinking Memory Mechanisms of Foundation Agents**, arXiv 2602.06052 (substrate x cognitive mechanism x subject). [search] https://arxiv.org/abs/2602.06052
- **From Storage to Experience: A Survey on the Evolution of LLM Agent Memory Mechanisms**, arXiv 2605.06716 (linear / vector / structured; tiered vs semantic graph). [search] https://arxiv.org/abs/2605.06716
- Wu et al. **From Human Memory to AI Memory**, arXiv 2504.15965. [search] https://arxiv.org/abs/2504.15965
- Relevance to ARES: use for vocabulary (episodic = exploration graph; semantic = asset graph; procedural = skills) and for the warning in 2602.19320 that memory benchmarks are weakly aligned to real task utility. This warning is a reason to build an ARES-specific eval rather than trust generic memory scores.
- Decision GT: Not GT; framing and taxonomy only.

### 4.5 Episodic-Semantic Memory Architecture for Long-Horizon Scientific Agents
- arXiv 2605.17625 (2026). [search, snippet only] https://arxiv.org/abs/2605.17625
- Relevance: another episodic/semantic split in a long-horizon agent; not read, no GT claim.

---

## 5. Provenance, lineage, and claim-to-evidence audit of agent reasoning

### 5.1 LEDGER: Claim-to-Evidence Trace Graphs for Auditing LLM Agents
- Authors: Daehong Kim, Haichao Miao, Shusen Liu. Aug 2026. arXiv 2608.18398. [read, abstract only]
- Link: https://arxiv.org/abs/2608.18398
- Summary: Layered trace graphs over observed agent sessions: raw Trace Records grouped into Evidence and Workflow nodes, artifacts as evidence anchors, typed semantic edges linking claims to supporting actions, artifacts, checks. Qualitative examples only; no quantitative results.
- Relevance to ARES: Closest conceptual match to `derived_from` / `yields` / `proves` lineage plus evidence anchors. Supports the claim that provenance should be typed edges to evidence, not a log. No numbers, so not a GT.

### 5.2 From Agent Traces to Trust (survey of evidence tracing and execution provenance in agents)
- June 2026, arXiv 2606.04990. Points to W3C PROV-DM as a data model. [search]
- Link: https://arxiv.org/abs/2606.04990
- Relevance: a standard vocabulary (W3C PROV: entity/activity/agent; wasDerivedFrom, wasGeneratedBy) that maps onto ARES's fact/intent/derived_from/yields. PROV spec: https://www.w3.org/TR/prov-dm/ [memory]

### 5.3 Others (snippet-level only, not read)
- VeriGraph: evidence DAG externalizing agent reasoning, arXiv 2606.16603. https://arxiv.org/abs/2606.16603
- From Fluent to Verifiable: Claim-Level Auditability, arXiv 2602.13855 (proposes provenance coverage and soundness metrics). https://arxiv.org/abs/2602.13855
- AgentTrails, arXiv 2607.18816 (notes provenance quality lacks ground-truth benchmarks). https://arxiv.org/abs/2607.18816
- Relevance: the "provenance coverage and soundness" metrics (2602.13855) are a candidate way to measure whether ARES facts and findings are actually traceable to executed evidence. 2607.18816's remark that no provenance ground truth exists means ARES would need to define its own.

---

## 6. Seminal background (all [memory], IDs not re-fetched; verify before formal citation)

- Park et al. **Generative Agents** (memory stream + reflection + retrieval by recency/importance/relevance), UIST 2023. https://arxiv.org/abs/2304.03442
- Packer et al. **MemGPT** (OS-style tiered context: main context vs external archival storage), 2023. https://arxiv.org/abs/2310.08560
- Shinn et al. **Reflexion** (verbal self-reflection stored as episodic memory), NeurIPS 2023. https://arxiv.org/abs/2303.11366
- Wang et al. **Voyager** (skill library as procedural memory, lifelong learning in Minecraft), 2023. https://arxiv.org/abs/2305.16291 (not confirmed in search this session)
- Sumers et al. **CoALA: Cognitive Architectures for Language Agents** (working/episodic/semantic/procedural taxonomy), TMLR 2024. https://arxiv.org/abs/2309.02427
- Edge et al. **From Local to Global: A Graph RAG Approach** (GraphRAG: entity graph + community summaries), 2024. https://arxiv.org/abs/2404.16130 ; Gutierrez et al. **HippoRAG** (NeurIPS 2024), https://arxiv.org/abs/2405.14831
- Relevance: vocabulary and the retrieval/summarization lineage behind the "digest" and community-summary ideas (GraphRAG communities are the published analogue of ARTEX's cold-node digests). None are security-specific; none are GT for ARES.

---

## 7. What the literature suggests for ARES's graph (claims only, no implementation)

1. **Externalizing state into a graph is well supported.** Independent 2026 works (Intentest, ChainGraph, the ROS workflow) and the older PentestGPT task tree all report that moving state out of the transcript helps, and Incalmo's ablation attributes more value to explicit state plus abstraction than to model size. However nearly all quantitative claims are author-reported on self-built CTF/lab benchmarks, several single-run or n=5. Evidence is consistent in direction, weak in rigor.
2. **The strongest published analogue to the Exploration Graph is Intentest's fact-intent DAG**, which matches the "facts constrain intents" lineage. ARES goes further in two ways the literature does not report: a distinct finding/verdict tier tied to executed PoC, and a global asset layer with dedup. No paper found evaluates a dual-graph (global asset + per-run reasoning) design, so that part is unvalidated novelty, not validated practice.
3. **Graph structure alone may not drive the gain.** Excalibur attributes persistent failures to difficulty/horizon estimation and context load; G-CTR's gain came from a derived analytic digest; Intentest's ablation separates state graph from retrieval priors; Incalmo credits the action abstraction. Claim: graph, derived analysis over the graph, and action layer are separable factors and should be ablated separately.
4. **Edges that encode pre/post-conditions enable path queries (chains, choke points, severity promotion); lineage-only edges do not.** ChainGraph and MulVAL-style graphs get their analytic power from conditions. ARES's four lineage relations answer "why", not "what does this unlock". This is an open question, not an established deficiency.
5. **Deterministic/logic attack graphs trade coverage for noise.** The only quantified data point (53.7% ground-truth coverage, 83.9% noise paths) suggests that automatically derived graphs are far from clean, which supports ARES's choice of agent-authored typed nodes with confidence labels, but also suggests measuring graph quality explicitly.
6. **Time and validity.** Zep/Graphiti's bi-temporal facts are the best-developed treatment of facts that stop being true; pentest state changes (ports close, creds rotate, patches land). The literature offers a pattern but no pentest evaluation.
7. **Graph memory gains over flat memory may be modest in some regimes.** Mem0 reports about 2% from adding graph memory on conversational recall; Anatomy of Agentic Memory warns that memory benchmarks are saturated and misaligned with task utility. Claim: the benefit of the graph in ARES must be measured on ARES-like tasks, not assumed from generic memory benchmarks.
8. **Provenance as typed edges to evidence is an emerging consensus** (LEDGER, VeriGraph, PROV-DM-based survey, claim-level auditability), with proposed metrics (provenance coverage and soundness). No security-specific provenance benchmark exists; AgentTrails explicitly notes the lack of ground truth.
9. **Typed/closed vs open schemas.** A-Mem-style open, self-rewriting links are the main alternative to ARES's closed vocabulary and immutable-fact discipline. No head-to-head on security tasks was found.
10. **No shared-state benchmark for persistent cyber-agent world models was found** (search found none in 2026). Any ground truth for graph design would have to be built from CTF/range benchmarks cited above (CyBench per 3.1, GOAD, the multi-host environments in Incalmo) plus ablations.

### Candidate decision-vault ground-truth sources (ranked)
1. Incalmo (2501.16466): multi-host environments, quantified ablation.
2. Intentest (2609.07344): state-graph and retrieval ablations on CTF tasks (needs full-paper read).
3. G-CTR (2601.05887): digest on/off over 44 cyber-range runs.
4. Excalibur (2602.17622): failure taxonomy plus three benchmarks.
5. 2609.15523: graph-quality metrics (coverage vs noise) on CyBench.

## 8. Gaps and caveats
- Only abstract pages were fetched; no PDFs were read. Method internals (node/edge schemas, baselines, benchmark availability, reproducibility) are unverified for every entry.
- Several 2026 IDs (2609.xxxx, 2610.xxxx) were confirmed to resolve and match their titles via arXiv abstract pages, but I did not verify peer-review status.
- Section 6 and 3.3 citations are from background knowledge only.
- Not searched/covered: Semantic Scholar and Google Scholar directly (only web search was used); IEEE S&P / NDSS / CCS proceedings were not individually queried beyond what search surfaced; no paper on Cairn, HackSynth or AutoPentester was found or verified.
- Suggestion for manual follow-up (ResearchRabbit is not scriptable): seed a collection with 2609.07344, 2610.20902, 2501.16466 and 2501.13956 and export the citation network to find additional pentest-graph papers.
