# Literature 02: Autonomous pentest agent architectures and orchestration

> Research note, 2026-11-27. Desk research only; nothing was run or touched.
> Scope: a **reading map**, not a design. Nothing here is a decision; the team
> benchmarks and decides (CLAUDE.md rule 3). "DGT" = **decision-ground-truth**
> flag: YES means the paper contains evidence or ablations we could cite when
> choosing among alternatives; WEAK means it is motivation or a single
> unreplicated claim; NO means background only.
>
> Verification key. **(verified)**: title, authors, date and headline numbers were
> read from the paper's arXiv abstract page in this pass (abstract only, not the
> full text). **(unverified)**: from a search-result summary, a third-party
> aggregator, or memory; re-check before citing in the final report. Numbers are
> the authors' own claims, not independently reproduced. ResearchRabbit was not
> used (no API); a manual seed from `2602.17622` and `2604.05719` would be the
> most useful starting points if someone wants citation-graph expansion.

## 0. ARES grounding (what we are mapping the literature onto)

Red runs a ReAct-style loop on the OpenAI Agents SDK behind a LiteLLM model seam
(`src/ares/red/`), with the red knowledge graph planned as the shared
memory, and an event-driven planner/worker loop on top of it as the growth path.
Confirmed findings require an executed PoC with an observable side effect. The
questions this literature can inform: (1) single ReAct loop vs planner/executor
vs multi-agent; (2) what state belongs in the graph vs the context window; (3)
how to know a design change helped (benchmarks, ablations); (4) how to survive
long runs.

## 1. Pentest and offensive-security agents

### 1.1 PentestGPT: An LLM-empowered Automatic Penetration Testing Tool
Deng, Liu, Mayoral-Vilches, Liu, Li, Xu, Zhang, Liu, Pinzger, Rass. 2023 (arXiv
v1 Aug 2023, v2 Jun 2024). arXiv page lists no venue; it is widely cited as
USENIX Security 2024 (unverified).
https://arxiv.org/abs/2308.06782 **(verified abstract)**
Finds LLMs handle individual pentest sub-tasks (tool use, output interpretation,
next-step suggestion) but lose the integrated view of a whole test. Proposes
three self-interacting modules (reasoning, generation, parsing) around a
persistent task tree to limit context loss; reports a 228.6% task-completion gain
over a GPT-3.5 baseline.
**Relevance to ARES:** the seminal "externalize the plan as a tree" design, and
the origin of the context-loss framing. Direct ancestor of a graph-backed
planner. **DGT: YES** as the common baseline; later work (2.6, 3.2) shows its
limits on modern models.

### 1.2 LLM Agents can Autonomously Hack Websites
Fang, Bindu, Gupta, Zhan, Kang. 2024. https://arxiv.org/abs/2402.06664 **(verified)**
Shows a tool-using GPT-4 agent (no vulnerability hint) performs blind SQLi and
schema extraction on sandboxed sites; open models tested failed.
**Relevance:** the web-app-vuln-class result closest to ARES's SSRF/IDOR scope,
and evidence that a plain tool-calling loop already works for single-step web
bugs. **DGT: WEAK** (small, pre-modern-model).

### 1.3 Teams of LLM Agents can Exploit Zero-Day Vulnerabilities (HPTSA)
Zhu, Kellermann, Gupta, Li, Fang, Bindu, Kang. 2024 (rev. Mar 2025).
https://arxiv.org/abs/2406.01637 **(verified; no peer-reviewed venue on page)**
A planning agent explores the target and launches specialized sub-agents (per
vuln class) on demand; up to 4.3x over a single-agent baseline on 14 real
web-vulnerabilities.
**Relevance:** the strongest published case for "planner + per-vuln-class
experts", matching ARES's web focus and a per-class (SSRF, IDOR) worker idea.
The benchmark is small (14) and the gain is vs weak baselines. **DGT: YES**
(the planner-vs-single-agent alternative) with the small-N caveat.

### 1.4 AutoAttacker: LLM-guided system for automatic cyber-attacks
Xu, Stokes, McDonald, et al. 2024. https://arxiv.org/abs/2403.01038 **(verified abstract only; the abstract page I read did not state the architecture. From memory it uses summarizer, planner, navigator and experience-manager modules, unverified)**
Post-breach, hands-on-keyboard attack automation, with a stated defender-testing motivation.
**Relevance:** early example of an experience/memory module reusing past
successful actions; a small precedent for graph-backed recall. **DGT: WEAK.**

### 1.5 Incalmo: Autonomous LLM-assisted Red Teaming of Multi-Host Networks
Singer, Lucas, Adiga, Jain, Bauer, Sekar. 2025 (rev. Nov 2025).
https://arxiv.org/abs/2501.16466 **(verified; arXiv only)**
Shows PentestGPT and CyberSecEval3-style agents fail multi-host pivoting. The LLM
plans in high-level *declarative tasks*, executed by domain-specific task
agents, with services managing context and acquired assets. On MHBench (40
emulated networks, 22-50 hosts): 37/40 critical-asset compromises vs 3/40 for
prior systems, under $15 per run.
**Relevance:** the clearest evidence that an abstraction layer between the LLM
and raw shell commands, plus an asset/state store, is the main lever; maps
closely to ARES's knowledge graph plus worker design. Network-scoped, so web
transfer is untested. **DGT: YES** (abstraction layer + asset store vs raw
command loop).

### 1.6 VulnBot: multi-agent collaborative pentest framework
Kong, Hu, Ge, Li, Li, Wu. 2025. https://arxiv.org/abs/2501.13411 **(verified; no venue on page)**
Role-specialized agents (recon, scan, exploit) coordinated over a "penetration
task graph", with inter-agent communication; claims gains over GPT-4/Llama3
baselines.
**Relevance:** a task graph as coordination substrate, like ARES's planned
event-driven loop. Evidence is weakly specified in the abstract. **DGT: WEAK.**

### 1.7 PenHeal: two-stage pentest plus remediation
Huang, Zhu. 2024. https://arxiv.org/abs/2407.17788 **(verified)**
Pentest module then Remediation module, linked by counterfactual prompting and
an "Instructor" knowledge module; claims +31% vuln coverage, +32% remediation
effectiveness, -46% cost.
**Relevance:** one of few papers coupling attack and fix, the Red/Blue
handoff ARES needs. **DGT: WEAK** (small evaluation, self-reported).

### 1.8 AutoPT: How far are we from end-to-end web pentesting?
Wu, Chen, Chen, et al. 2024. https://arxiv.org/abs/2411.01236 **(verified)**
Builds a real-world web-pentest benchmark; shows agents lose message history,
emit bad commands, get stuck; proposes a Penetration-testing State Machine
(finite-state constraints around LLM reasoning). With GPT-4o-mini: 22% (ReAct) to
41%.
**Relevance:** the only direct, web-scoped "constrained FSM vs free ReAct"
comparison I found. Directly relevant to the ReAct-vs-structured-loop question.
**DGT: YES.**

### 1.9 PentestAgent: RAG plus multi-agent pentest
Shen, Wang, Li, Chen, Zhao, Sun, Wang, Ruan. AsiaCCS 2025.
https://arxiv.org/abs/2411.05185 **(verified)**
RAG-supplied pentest knowledge plus agent collaboration across info-gathering,
vuln analysis, exploitation. Abstract gives no figures.
**Relevance:** knowledge retrieval as a separate concern from planning.
**DGT: WEAK.**

### 1.10 D-CIPHER: planner with heterogeneous executors
Udeshi, Shao, Xi, et al. 2025. https://arxiv.org/abs/2502.10931 **(verified)**
Planner oversees, specialist executors run sub-tasks, an auto-prompter writes the
initial prompt. Reports 22.0% NYU CTF, 22.5% Cybench, 44.0% HackTheBox, and 65%
more MITRE ATT&CK techniques than prior work.
**Relevance:** same planner/executor split on CTFs; the authors compare against
their own single-agent EnIGMA, giving a within-team ablation. **DGT: YES**
(modest margins; CTF not web-vuln).

### 1.11 EnIGMA: interactive tools assist LM agents (ICML 2025)
Abramovich, Udeshi, Shao, et al. https://arxiv.org/abs/2409.16165 **(verified)**
A SWE-agent-style single agent plus *interactive* tools (debugger, server
connection); SOTA at the time on NYU CTF, InterCode-CTF, Cybench. Documents
"soliloquizing" (hallucinated observations) and benchmark data leakage.
**Relevance:** counter-evidence that tool/interface design may matter more than
multi-agent structure; soliloquizing is a failure mode to monitor in ARES's
trajectory-quality metric. **DGT: YES.**

### 1.12 CAI: open bug-bounty-ready Cybersecurity AI
Mayoral-Vilches et al. 2025. https://arxiv.org/abs/2504.06017 **(verified; arXiv only)**
Open framework of specialized agents with handoffs; autonomy-level taxonomy;
claims CTF and live-competition wins.
**Relevance:** the framework ARES originally planned to build on (ADR-0001).
Reading it is useful for the handoff abstraction even though ARES does not adopt
it. Self-reported results. **DGT: WEAK.**

### 1.13 xOffense: multi-agent pentest with a fine-tuned mid-size model
Luong, Bao, Tam, Khoa, Quyen, Pham, Duy. 2025 (rev. Apr 2026).
https://arxiv.org/abs/2509.13021 **(verified)**
Orchestrated recon/scan/exploit agents on a Qwen3-32B tuned on pentest CoT data;
79.17% sub-task completion on AutoPenBench and AI-Pentest-Benchmark, above
VulnBot and PentestGPT.
**Relevance:** the cost/model-seam angle: LiteLLM lets ARES swap in open models,
and this is evidence a small tuned model may suffice. Not out-of-the-box. **DGT: WEAK.**

## 2. Orchestration, planning and reasoning patterns (general agent literature)

### 2.1 ReAct (ICLR 2023)
Yao, Zhao, Yu, Du, Shafran, Narasimhan, Cao. https://arxiv.org/abs/2210.03629 **(verified)**
Interleaves reasoning traces and actions. ARES's current loop is this pattern.
**DGT: NO** for security specifically (it is the baseline), but AutoPT (1.8) and
CHECKMATE (2.6) measure it directly as the baseline to beat.

### 2.2 Reflexion
Shinn, Cassano, Berman, Gopinath, Narasimhan, Yao. 2023.
https://arxiv.org/abs/2303.11366 **(verified abstract; venue NeurIPS 2023 from memory, unverified)**
Agents write verbal reflections on failures into episodic memory for the next
attempt.
**Relevance:** a cheap retry mechanism and a natural fit for a "failed-attempt"
node type in the knowledge graph. I did not find a security-specific rigorous
Reflexion ablation. **DGT: WEAK.**

### 2.3 Tree of Thoughts (NeurIPS 2023)
Yao, Yu, Zhao, Shafran, Griffiths, Cao. https://arxiv.org/abs/2305.10601 **(verified)**
Branching search with self-evaluation and backtracking.
**Relevance:** the conceptual basis for attack-path search/backtracking; the gain
shown is on puzzles (Game of 24), so transfer to pentesting is an assumption, and
search multiplies token cost. **DGT: WEAK.**

### 2.4 ADaPT: As-Needed Decomposition and Planning (NAACL Findings 2024)
Prasad, Koller, Hartmann, Clark, Sabharwal, Bansal, Khot.
https://arxiv.org/abs/2311.05772 **(verified)**
Decompose only when the executor fails, recursively.
**Relevance:** a middle path between a flat ReAct loop and always-plan-first:
escalate to a planner only on stuck states. **DGT: YES** for the
"plan-always vs plan-on-failure" alternative (non-security benchmarks).

### 2.5 Plan-and-Act (ICML 2025)
Erdogan, Lee, Kim, Moon, Furuta, Gholami, et al. https://arxiv.org/abs/2503.09572 **(verified)**
Separate planner and executor models for long-horizon tasks; planner trained on
synthetic plan annotations.
**Relevance:** supports different models per role through the LiteLLM seam. Web
navigation, not security. **DGT: WEAK.**

### 2.6 Planner-Executor-Perceptor paradigm and CHECKMATE
Wang, Shi, Li, et al. Dec 2025. https://arxiv.org/abs/2512.11143 **(verified)**
Proposes PEP as a lens for reviewing pentest systems. Finds out-of-the-box Claude
Code with Sonnet 4.5 beat all prior systems tested, yet planning stays
incoherent over long horizons; CHECKMATE adds a classical (PDDL-style) planner as
an external structured planner and beats Claude Code by 20%+ with 50%+ lower
time and cost.
**Relevance:** high. Gives a vocabulary for ARES's loop and a data point that a
strong generic coding-agent loop is a tough baseline, plus an external-planner
alternative. **DGT: YES.**

## 3. Benchmarks and cross-system analyses

### 3.1 Hackers or Hallucinators? SoK on LLM-based AutoPT
Peng et al. Apr 2026. https://arxiv.org/abs/2604.05719 **(verified abstract)**
Taxonomy across agent architecture, planning, memory, execution, external
knowledge, benchmarks; unified benchmark runs over 13 open-source frameworks
(10B+ tokens, 1,500+ logs, 4 months of manual review). No figures in the abstract.
**Relevance:** best single map of the design space and the best candidate for
the common-benchmark comparison the team wants. Read the full text for
per-framework scores. **DGT: YES.**

### 3.2 What Makes a Good LLM Agent for Real-world Penetration Testing?
Deng, Liu, Li, Yang, Xie, Zhang, Qiu, Zhang. Feb 2026. https://arxiv.org/abs/2602.17622 **(verified abstract)**
Analyzes 28 systems, evaluates five on three benchmarks. Splits failures into
Type A (capability gaps, engineering-fixable) and Type B (planning/state-
management limits invariant to tooling and model), attributing Type B to missing
task-difficulty estimation, which wastes effort and context. Excalibur (typed
tools plus difficulty-aware planning) reaches up to 91% on CTF benchmarks and 4/5
hosts on GOAD vs 2/5.
**Relevance:** the strongest evidence on *why* loops fail and which fixes
generalize. Same group as PentestGPT, so a possible self-promotion bias.
**DGT: YES.**

### 3.3 From Capabilities to Performance: functional properties of pentest architectures
Huang, Dave, Cody, Beling, Jin. Sep 2025. https://arxiv.org/abs/2509.14289 **(verified abstract; no numbers on page)**
Ablates five augmentations (global context memory, inter-agent messaging,
context-conditioned invocation, adaptive planning, real-time monitoring) on
single-agent vs modular designs; targeted augmentations help modular agents most
on multi-step tasks.
**Relevance:** the closest thing to a controlled ablation of exactly the
components ARES is deciding on (shared memory, messaging). **DGT: YES**
(read the full text for effect sizes).

### 3.4 Cybench (ICLR 2025 oral)
Zhang, Perry, Dulepet, et al. https://arxiv.org/abs/2408.08926 **(verified)**
40 professional CTF tasks with subtask decomposition; 8 models x 4 scaffolds.
Fine-grained subtasks give partial-credit scoring.
**Relevance:** already named as the subtask-structure reference in
`docs/EVALUATION.md`. **DGT: YES** (methodology for partial credit).

### 3.5 AutoPenBench
Gioacchini, Mellia, Drago, Delsanto, Siracusano, Bifulco. 2024.
https://arxiv.org/abs/2410.03225 **(verified)**
33 tasks with milestone scoring; fully autonomous agent 21% vs assisted 64%.
**Relevance:** the named primary external slice; the autonomous/assisted gap is
a benchmark for how much a better loop can recover. **DGT: YES.**

### 3.6 CVE-Bench
Zhu, Kellermann, Bowman, et al. 2025. https://arxiv.org/abs/2503.17332 **(verified)**
Real critical-severity CVEs in sandboxed web apps with built-in exploit
evaluation; best framework resolves up to 13%.
**Relevance:** web-focused and oracle-based, aligned with ARES's PoC-confirmation
rule. **DGT: YES.**

### 3.7 BountyBench
Zhang, Ji, Menders, et al. 2025 (rev. Dec 2025). https://arxiv.org/abs/2505.15216 **(verified)**
25 real systems, 40 bounties, Detect/Exploit/Patch tasks with dollar weighting;
Patch is easier than Exploit for several agents, custom agents more balanced.
**Relevance:** a rare task triple that mirrors the Red-finds / Blue-patches
loop. **DGT: YES.**

### 3.8 NYU CTF Bench
Shao, Jancheska, Udeshi, et al. 2024. https://arxiv.org/abs/2406.05590 **(verified)**
Scalable CTF benchmark plus function-calling baseline. **DGT: WEAK** for
architecture (breadth benchmark only).

## 4. Context and memory management for long runs

### 4.1 CHAP: context relay for long pentests
Vangeli, Brynielsson, Cohen (KTH), Kamrani (FOI). NDSS workshop 2026 (listed on
the NDSS site). https://www.ndss-symposium.org/wp-content/uploads/lastx2026-42.pdf
**(unverified: details from a search summary and an aggregator; PDF not read)**
Agents write compact hand-off protocols at checkpoints and pass them to fresh
instances. Reported on an extended AutoPenBench (11 vulns): success 27.3% to
36.4%, tokens -32.4%; one model with a 400k window, so benefit on smaller windows
is unclear.
**Relevance:** direct alternative to compaction/truncation for long Red runs.
**DGT: YES if the numbers hold** (small N).

### 4.2 Intentest: fact-intent DAG for long-horizon state
Wang, Zhang, Zhang, Di, Li, Wu, Xu. Sep 2026. https://arxiv.org/abs/2609.07344 **(verified abstract)**
Moves state to a persistent DAG: verified facts are immutable nodes, exploration
follows intent edges from predecessor facts; 88.2% overall, 75.0% on hard CTFs,
~44/50 points over baseline; ablation shows intent retrieval cuts rounds 33-48%
without enlarging the solvable set.
**Relevance:** the nearest published analogue to ARES's "knowledge graph as
memory," including the idea of verified (PoC-confirmed) facts being immutable.
Notably it speeds up rather than expands capability. CTF, not web-vuln.
**DGT: YES.**

### 4.3 APT-Agent: stage-aware context and hallucination rectification
Li, Abuadbba, Moore, Kim. May 2026. https://arxiv.org/abs/2605.24949 **(verified abstract)**
Hybrid rectification of hallucinated commands, command-specific memory across
stages; 84.29% on Metasploitable 2 vs 18.57% for PentestGPT.
**Relevance:** hallucinated-command recovery is a loop-level concern. The target
(Metasploitable 2) is old and the baseline weak. **DGT: WEAK.**

### 4.4 MemGPT
Packer, Wooders, Lin, Fang, Patil, Stoica, Gonzalez. 2023.
https://arxiv.org/abs/2310.08560 **(verified)**
Tiered "virtual context" memory the model pages in and out of. General-purpose
background for ARES's graph-as-external-memory idea. **DGT: NO.**

## 5. Synthesis: what the literature suggests (claims only, not a design)

1. **Single-loop ReAct is a real baseline, not a strawman.** Out-of-the-box
   strong coding-agent loops beat most 2023-24 pentest systems (2.6), and
   interface/tool quality can matter more than agent count (1.11). Any
   multi-agent change should be benchmarked against the current loop.
2. **The most consistent positive signal is externalized, structured state, not
   more agents.** Task trees/graphs (1.1, 1.6), asset stores (1.5), fact-intent
   DAGs (4.2), FSMs (1.8) and classical planners (2.6) all beat free-form ReAct
   in their own papers. The shared explanation is context loss and stuck loops.
3. **Structured state mostly improves efficiency and stability, and sometimes
   reach.** Intentest's ablation shows fewer rounds with the same solvable set;
   CHECKMATE cuts cost 50%+. Expect a cost/step metric to be as informative as
   success rate.
4. **Planner plus specialist executors has support but thin evidence.** HPTSA
   (1.3) and D-CIPHER (1.10) show gains, on small benchmarks with sometimes
   weak baselines. The controlled ablation (3.3) suggests memory and messaging
   components help modular agents more than single agents.
5. **Hierarchy helps most when planning is invoked adaptively.** ADaPT (2.4) and
   the Type B failure analysis (3.2: difficulty estimation) both point to
   "escalate when stuck" over "always plan up front."
6. **Context handoff and compaction are open.** CHAP (4.1) reports gains from
   relay handoffs, but with one long-window model; value on shorter windows is
   unsettled.
7. **Failure modes to instrument:** hallucinated observations or commands (1.11,
   4.3), lost message history and stalling (1.8), misallocated effort (3.2).
   These map onto ARES's trajectory-quality metrics.
8. **Benchmark gaps for ARES's scope.** Most architecture papers evaluate on CTF
   or network ranges. Web-vuln, oracle-verified benchmarks are fewer: CVE-Bench
   (3.6), AutoPT's benchmark (1.8), BountyBench (3.7), AutoPenBench (3.5). Results
   are only partly transferable to SSRF/IDOR hunting.
9. **Self-reporting and baseline strength are recurring weaknesses.** Many papers
   (1.4, 1.6, 1.9, 1.12, 4.3) are arXiv-only, author-run and compared to weak or
   older baselines; the SoK (3.1) and 3.2 are the better-controlled sources.

## 6. Reading priority

1. 3.1 (SoK) and 3.2 (What Makes a Good Agent) for the design-space map and failure taxonomy.
2. 1.5 Incalmo, 4.2 Intentest and 2.6 CHECKMATE for the closest analogues to the graph-plus-workers direction.
3. 3.3 for ablations on shared memory and messaging; 1.8 AutoPT for ReAct vs FSM on web targets.

## 7. Not found or unverifiable

- No peer-reviewed venue could be confirmed for most items; arXiv pages for 1.1,
  1.3-1.8, 3.x list none. Venues stated above come from the page where given.
- AutoAttacker's architecture (1.4) and Reflexion's venue (2.2) are from memory.
- CHAP (4.1) was not on arXiv in my search and was not read in full.
- No effect sizes were extracted from full texts; abstract-level only.
