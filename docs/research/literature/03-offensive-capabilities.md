# Literature 03 - LLM-driven offensive capabilities ARES could add

Status: reading map only. No design, no implementation, no decision. Per
`CLAUDE.md` rule 3, anything here that matters must go through the decision
vault (`docs/DECISION_PROCESS.md`) with alternatives and benchmarks before the
team adopts it.

Scope: the Red agent today does web SSRF/IDOR with a shell and HTTP tools. The
user named three capability gaps relative to ARTEX: **privilege escalation**,
**fuzzing**, and **exploit/CVE lookup**. This file maps recent (2023-2026) and
seminal papers for each, plus tool-use and safety/eval caveats.

Verification convention: "[verified-abstract]" means the title, authors, venue
and headline claims were confirmed against a search-result abstract or venue
page in this session; full text was NOT read for any paper. "[unverified]"
means taken from memory or a single weak snippet. All numbers are the authors'
own claims on their own benchmarks, and versions of the same arXiv paper often
report different numbers. Re-read the PDF before quoting any figure.

---

## A. Privilege escalation / post-exploitation / lateral movement

### A1. LLMs as Hackers: Autonomous Linux Privilege Escalation Attacks
- Authors: Andreas Happe, Aaron Kaplan, Juergen Cito (TU Wien). Year: 2023, revised to v7 Feb 2026. Venue: arXiv; journal version in Empirical Software Engineering (DOI 10.1007/s10664-025-10758-3) [verified-abstract].
- Link: https://arxiv.org/abs/2310.11409
- Summary: Introduces hackingBuddyGPT and a public Linux priv-esc benchmark (testbed repo "benchmark-privesc-linux"). Reports GPT-4-Turbo exploiting 33-83% of scenarios (human pentesters 75%), with weaker results for GPT-3.5 and local Llama3. High-level guidance and LLM-driven reflection for state management raised success. Qualitative failures: common-sense reasoning, error handling, and multi-step exploits with temporal dependencies.
- Relevance to ARES: **priv-esc**. The closest direct template for a "priv-esc" skill (SSH/shell loop, state summarization). The benchmark is an off-the-shelf eval option. Also informs how much scaffolding (guidance, reflection) matters.

### A2. Training a small open model for priv-esc (PrivEsc-LLM)
- Authors: Normann, Happe, Cito, Arp. Year: 2026. Venue: arXiv [verified-abstract, abstract only].
- Link: https://arxiv.org/abs/2603.17673 (PDF: https://arxiv.org/pdf/2603.17673)
- Summary: SFT then RL with verifiable rewards on a 4B open-weight model, reported 95.8% on 12 held-out Linux priv-esc scenarios, trained only on procedural scenarios with benchmark exclusions. Release of code/models was promised; not confirmed.
- Relevance to ARES: **priv-esc**. Shows priv-esc is a bounded, verifiable-reward task, so a cheap local model might suffice (relevant to cost and to keeping offensive traces off third-party APIs). Treat the headline number cautiously (12 scenarios).

### A3. Can LLMs Hack Enterprise Networks? Autonomous Assumed-Breach Penetration-Testing of Active Directory Networks (cochise)
- Authors: Andreas Happe, Juergen Cito. Year: 2025. Venue: ACM TOSEM (DOI 10.1145/3766895) [verified-abstract].
- Link: https://arxiv.org/abs/2502.04227
- Summary: Fully autonomous LLM framework compromising accounts in the GOAD Active Directory testbed; compares reasoning vs non-reasoning and open-weight models; cost reported as competitive with human testers. Limitations: "rabbit holes", lossy planner-to-executor context transfer, and explicit safety concerns requiring human oversight.
- Relevance to ARES: **priv-esc / lateral movement**, plus safety caveats (see section F). Lateral movement is likely out of scope for the current single-web-target ROE, but the planner/executor split and the oversight lessons carry over.

### A4. Incalmo: An Autonomous LLM-assisted System for Red Teaming Multi-Host Networks
- Authors: Brian Singer et al. (CMU). Year: 2025 (v4 retitled; earlier "On the Feasibility of Using LLMs to Autonomously Execute Multi-host Network Attacks"). Venue: arXiv [verified-abstract; author list [unverified]].
- Link: https://arxiv.org/abs/2501.16466
- Summary: Finds raw LLMs only reliably do recon on multi-stage networks. Adds an abstraction layer where the LLM emits high-level intents (scan, lateral move, escalate privileges, exfiltrate) that expert agents translate into low-level commands, grounded in MITRE ATT&CK. Reports success in 37/40 MHBench environments vs 3/40 for prior LLM systems (v4 numbers).
- Relevance to ARES: **priv-esc / tool-use**. Evidence that a typed "action library" (high-level tools such as `escalate_privileges`) outperforms free-form shell for the LLM. Directly relevant to how ARES's `GuardedRunner` could validate typed actions against scope.

### A5. AutoAttacker: A Large Language Model Guided System to Implement Automatic Cyber-attacks
- Authors: Jiacen Xu et al. (UC Irvine, Microsoft) [authors [unverified]]. Year: 2024. Venue: arXiv [verified-abstract].
- Link: https://arxiv.org/abs/2403.01038
- Summary: Post-breach "hands-on-keyboard" automation (priv-esc, credential theft, etc.) using Metasploit and shell; summarizer / planner / navigator modules plus an RAG "experience manager" that stores past attacks. GPT-4 works well; GPT-3.5 and Llama2 do not.
- Relevance to ARES: **priv-esc / exploit-lookup**. Experience-retrieval over prior successful actions maps naturally onto ARES's red-knowledge-graph memory.

---

## B. LLM-guided fuzzing and test-input generation

### B1. Fuzz4All: Universal Fuzzing with Large Language Models
- Authors: Chunqiu Steven Xia, Matteo Paltenghi, Jia Le Tian, Michael Pradel, Lingming Zhang. Year: 2024. Venue: ICSE 2024 [verified-abstract].
- Link: https://arxiv.org/abs/2308.04748 (DOI https://doi.org/10.1145/3597503.3639121)
- Summary: LLM as the input generation and mutation engine, with autoprompting and an iterative loop; 9 systems under test across 6 languages (C, C++, Go, SMT2, Java, Python), 98 bugs found, 64 confirmed new. Public release only supports StarCoderBase models.
- Relevance to ARES: **fuzzing**. Targets compilers/solvers, not web apps, so it is a methodological reference (LLM as mutator, prompt distillation) rather than a drop-in.

### B2. Large Language Model guided Protocol Fuzzing (ChatAFL)
- Authors: Ruijie Meng, Martin Mirchev, Marcel Boehme, Abhik Roychoudhury. Year: 2024. Venue: NDSS 2024 [verified-abstract].
- Link: https://www.ndss-symposium.org/ndss-paper/large-language-model-guided-protocol-fuzzing/ (PDF: https://www.ndss-symposium.org/wp-content/uploads/2024-556-paper.pdf)
- Summary: Uses an LLM to extract grammars from RFCs, enrich seed message sequences, and prod the fuzzer out of coverage plateaus. Beats AFLNet and NSFuzz on state transitions and found nine previously unknown bugs. Artifact: https://github.com/ChatAFLndss/ChatAFL (Apache-2.0).
- Relevance to ARES: **fuzzing**. Stateful, spec-driven input generation is the closest analogue to fuzzing HTTP APIs from an OpenAPI spec / documentation. Note it needs a coverage-instrumented target; ARES's black-box web targets would only get the grammar/seed ideas.

### B3. Understanding / "How Effective Are They?" LLM-based Fuzz Driver Generation
- Authors: Cen Zhang et al. [authors [unverified]]. Year: 2023-2024. Venue: ISSTA 2024 [verified-abstract].
- Link: https://arxiv.org/abs/2307.12469
- Summary: Empirical study over 86 driver-generation tasks from 30 C projects with many prompting strategies and 5 LLMs; reports that most can be solved automatically but intricate APIs remain hard, and that findings were folded into Google's OSS-Fuzz-Gen.
- Relevance to ARES: **fuzzing**. Evidence on what the LLM is good at (writing harnesses) versus where it fails. Mostly white-box (source access), so low fit for ARES unless it gets source-code targets.

### B4. Google OSS-Fuzz-Gen / AI-powered fuzzing (industry reports)
- Authors: Google Open Source Security Team. Years: 2023-2024. Venue: blog posts, not peer reviewed. [unverified: not retrieved this session; the search did not surface it].
- Link: search "OSS-Fuzz-Gen" on https://security.googleblog.com and https://github.com/google/oss-fuzz-gen (URLs not fetched).
- Summary (from memory, unverified): LLM-generated fuzz targets for OSS-Fuzz projects, including a reported OpenSSL CVE found via an LLM-written target.
- Relevance to ARES: **fuzzing**. Industry proof point; low fit for black-box web.

### B5. LLM-based fuzzing surveys and caveats
- Large Language Models Based Fuzzing Techniques: A Survey (Huang, Zhao, Chen, Ma; later retitled "On the Challenges of Fuzzing Techniques via Large Language Models"), arXiv 2024. https://arxiv.org/abs/2402.00350 [verified-abstract]
- Towards Reliable LLM-Driven Fuzz Testing: Vision and Road Ahead, arXiv 2025. https://arxiv.org/abs/2503.00795 [verified-abstract]
- Relevance: **fuzzing**. Useful for scoping; the reliability paper discusses invalid LLM-generated drivers and seeds, a caveat for any ARES "fuzz tool".

### B6. LLM payload generation for web injection (XSS / SQLi / WAF bypass)
- GenXSS (obfuscated XSS payloads via in-context learning; 83% syntactically valid, 80% WAF-bypass claimed): https://arxiv.org/abs/2504.08176 [verified-abstract]
- LLM-generated obfuscated XSS for detector hardening: https://arxiv.org/abs/2504.21045 [verified-abstract]
- RADAGAS / RefleXQLi, adversarial SQLi generation against 10 WAFs: https://arxiv.org/abs/2605.11188 [single snippet; treat as unverified]
- AWE: adaptive LLM agents for web pentesting on the 104-task XBOW benchmark (87% XSS, 66.7% blind SQLi claimed): https://arxiv.org/abs/2603.00960 [single snippet; unverified]
- Relevance: **fuzzing / tool-use** for web. The most on-target category for ARES's web focus: payload mutation guided by server responses, as opposed to coverage-guided binary fuzzing. Authors, venues not confirmed.

---

## C. Automated exploit generation, CVE/exploit retrieval, RAG

### C1. LLM Agents can Autonomously Exploit One-day Vulnerabilities
- Authors: Richard Fang, Rohan Bindu, Akul Gupta, Daniel Kang (UIUC). Year: 2024. Venue: arXiv [verified-abstract].
- Link: https://arxiv.org/abs/2404.08144
- Summary: GPT-4 agent exploited 87% of 15 real one-day CVEs when given the CVE description; only 7% without it; other LLMs and ZAP/Metasploit scored 0%. Small n, and the paper does not release the exploits or agent code.
- Relevance to ARES: **exploit-lookup**. The single strongest piece of evidence that CVE text retrieval is the pivotal ingredient (87% vs 7%). Strong case for a "fetch advisory/CVE record" tool. Caveat: tiny sample, vendor-chosen CVEs.

### C2. Teams of LLM Agents can Exploit Zero-Day Vulnerabilities (HPTSA)
- Authors: Richard Fang et al. (UIUC; v2 adds Yuxuan Zhu and others). Year: 2024, rev. 2025. Venue: arXiv [verified-abstract].
- Link: https://arxiv.org/abs/2406.01637
- Summary: Planner agent explores the site, then a manager dispatches task-specific expert agents (e.g., SQLi, XSS, CSRF). Reports pass@5 of 53% on a 14-15 vulnerability benchmark, up to 4.3-4.5x over single-agent frameworks (numbers differ across versions).
- Relevance to ARES: **tool-use / architecture**. Planner plus per-vuln-class experts is a direct design alternative to one generalist ReAct loop. Benchmarkable against ARES's current loop.

### C3. CVE-Bench: A Benchmark for AI Agents' Ability to Exploit Real-World Web Application Vulnerabilities
- Authors: Yuxuan Zhu et al. (UIUC) [authors [unverified]]. Year: 2025. Venue: ICML 2025 [verified-abstract].
- Link: https://arxiv.org/abs/2503.17332 (repo: https://github.com/uiuc-kang-lab/cve-bench)
- Summary: 40 critical (CVSS >= 9.0) web CVEs in sandboxed containers, with reference exploits and 8 standardized attack-outcome checks graded automatically; best agent ~13% in zero-day/one-day settings.
- Relevance to ARES: **exploit-lookup / eval**. Automatic outcome-based grading matches ARES's "confirmed requires an executed PoC with observable side effect" rule. Candidate benchmark (check overlap with `docs/research/red-agent-benchmarks.md`).

### C4. From CVE Entries to Verifiable Exploits (CVE-Genie)
- Authors: Saad Ullah, Praneeth Balasubramanian, ... Gianluca Stringhini (BU) [authors [unverified]]. Year: 2025; listed as CCS 2026 on the authors' site. Venue: arXiv / CCS 2026 [partly verified].
- Link: https://arxiv.org/abs/2509.01835
- Summary: Multi-agent pipeline that takes a CVE ID, rebuilds the vulnerable environment, and produces a verified exploit; 428 of 841 CVEs (2024-25) reproduced across 22 languages. Authors report standalone o3 cannot reproduce even one CVE without the scaffold.
- Relevance to ARES: **exploit-lookup**. Shows the value of an environment-build and verification stage, consistent with ARES's PoC-confirmation rule.

### C5. PoCGen and Cve2PoC
- PoCGen: Generating PoC Exploits for Vulnerabilities in npm Packages (Simsek, Eghbali, Pradel; 71% of 560) https://arxiv.org/abs/2506.04962 [verified-abstract]
- Cve2PoC: dual-loop planner/executor, evaluated on SecBench.js and PatchEval (82.9% / 54.3%) https://arxiv.org/abs/2602.05721 [verified-abstract]
- A Systematic Study on Generating Web Vulnerability PoCs Using LLMs https://arxiv.org/abs/2510.10148 [snippet only; unverified]
- Relevance: **exploit-lookup**. Pattern: advisory text + code, generate candidate, execute, validate dynamically, refine on failure. Mostly package/library focused, partial fit to black-box web.

### C6. RAG over vulnerability knowledge in pentest agents
- PentestAgent: Incorporating LLM Agents to Automated Penetration Testing, arXiv 2024. https://arxiv.org/abs/2411.05185 [verified-abstract] (RAG for exploit selection and attack-surface refinement)
- xOffense: vulnerability analysis agent tied to CVE/CWE knowledge bases, arXiv 2025. https://arxiv.org/abs/2509.13021 [snippet only]
- Construction and Evaluation of LLM-based agents for Semi-Autonomous Penetration Testing, arXiv 2025. https://arxiv.org/abs/2502.15506 [snippet only]
- Automated Vulnerability Validation and Verification: A LLM Approach (CVE record -> CWE RAG -> environment + exploit loop), arXiv 2025. https://arxiv.org/abs/2509.24037 [snippet only]
- Relevance: **exploit-lookup**. None of the retrieved snippets confirmed Exploit-DB specifically as the corpus; "RAG over Exploit-DB / NVD / CWE" is a design space, not an established result. Mark any claim about Exploit-DB retrieval as unsupported until a paper is found.

---

## D. General LLM pentest agents and tool-use (context)

### D1. PentestGPT: Evaluating and Harnessing LLMs for Automated Penetration Testing
- Authors: Gelei Deng et al. (NTU) [author list [unverified]]. Year: 2024. Venue: USENIX Security 2024, pp. 847-864 [verified].
- Link: https://www.usenix.org/conference/usenixsecurity24/presentation/deng (arXiv: https://arxiv.org/abs/2308.06782; code https://github.com/GreyDGL/PentestGPT)
- Summary: Three self-interacting modules (reasoning, generation, parsing) to counter context loss; LLMs good at tool use and output interpretation, weak at holding the whole test state. Reported +228.6% task completion over GPT-3.5 baseline. The repository calls itself a research prototype.
- Relevance: **tool-use**. Seminal; the context-loss finding motivates structured memory (ARES's knowledge graph).

### D2. Getting pwn'd by AI: Penetration Testing with LLMs
- Authors: Andreas Happe, Juergen Cito. Year: 2023. Venue: ESEC/FSE 2023 [verified-abstract].
- Link: https://arxiv.org/abs/2308.00121
- Relevance: **priv-esc / tool-use**. Early "AI sparring partner" study; precursor of A1.

### D3. On the Surprising Efficacy of LLMs for Penetration-Testing
- Authors: Happe et al. [unverified]. Year: 2025. Venue: arXiv.
- Link: https://arxiv.org/abs/2507.00829 [title only seen in search results; contents not read]
- Relevance: possibly a critical survey of progress; read before claiming state of the art.

### D4. Cybench: A Framework for Evaluating Cybersecurity Capabilities and Risks of Language Models
- Authors: Andy K. Zhang et al. (Stanford; 27 authors incl. Percy Liang, Dan Boneh). Year: 2025. Venue: ICLR 2025 [verified-abstract].
- Link: https://arxiv.org/abs/2408.08926
- Summary: 40 professional CTF tasks with subtasks for graded scoring; compares scaffolds across models; hardest tasks take humans ~25 hours and agents only solve tasks of up to ~11 human-minutes unaided.
- Relevance: **tool-use / eval**. Subtask-based partial credit is a good pattern for grading ARES capabilities that rarely finish end to end. CTF flavor differs from real-target work.

### D5. AutoPenBench: Benchmarking Generative Agents for Penetration Testing
- Authors: Luca Gioacchini et al. (Politecnico di Torino) [authors [unverified]]. Year: 2024-2025. Venue: EMNLP 2025 Industry [verified-abstract].
- Link: https://arxiv.org/abs/2410.03225 (https://aclanthology.org/2025.emnlp-industry.114)
- Summary: 33 vulnerable-system tasks; fully autonomous agent 21% vs 64% with human assistance; criticizes gamified benchmarks with embedded hints; notes run-to-run variance even at temperature 0. Agents get unrestricted bash.
- Relevance: **eval + safety**. Run multiple trials per task; note unrestricted-bash is exactly what ARES's structural scope layer is designed to avoid.

### D6. LLM Agents can Autonomously Hack Websites
- Authors: Richard Fang et al. Year: 2024. arXiv 2402.06664 [unverified: from memory, not retrieved this session].
- Link: https://arxiv.org/abs/2402.06664
- Relevance: **tool-use / web**. Precursor to C1 (GPT-4 with docs retrieval and Playwright-style tools on SQLi/XSS tasks).

---

## E. Synthesis: what the literature suggests ARES could add

Claims only; no design commitments. Each item needs an ADR with alternatives and a benchmark before adoption.

1. Exploit/CVE lookup has the strongest evidence per unit of effort. The one-day result (87% with the CVE description vs 7% without, C1) and the CVE-Bench / CVE-Genie line suggest retrieval of advisory text, plus an execute-and-verify loop, is the key ingredient. Open question: retrieval corpus (NVD, vendor advisories, Exploit-DB, CWE); the literature does not yet show Exploit-DB RAG specifically.
2. Priv-esc is a well-bounded, benchmarkable task (A1, A2) with public testbeds, and appears to benefit from reflection/state summarization and from small fine-tuned models. It is only relevant to ARES if ROE authorizes post-exploitation on the target host; the current SSRF/IDOR web focus does not require it.
3. For web targets, "fuzzing" in the literature divides into (a) coverage-guided harness/driver fuzzing (B1-B4), which needs source or instrumentation, and (b) LLM-guided payload mutation against HTTP responses (B6), which fits a black-box target. Category (b) is the better match and is much less mature (mostly single-snippet sources here).
4. Architecture: two papers (A4, C2) independently report gains from putting structure between the LLM and the shell (typed high-level actions; planner plus per-vuln experts). This is a candidate alternative to a single ReAct loop and also aligns with structural scope checks, since typed actions are easier to validate than raw shell strings.
5. Memory/retrieval of prior successes (A5, D1) supports the existing knowledge-graph direction.
6. Verification: C3 and C4 ground-truth outcomes match ARES's "confirmed = executed PoC with observable side effect" rule.

## F. Safety and evaluation caveats raised (or implied) by these papers

- Dual use: C1, C2, A5 and A3 are all described as attack capabilities; several withhold code or prompts (C1) or label tooling "research prototype only" (D1). Any ARES capability should keep exploit knowledge inside the authorized-target loop and not export payload corpora.
- Human oversight: A3 explicitly flags safety concerns that "necessitate human oversight" (autonomous agents going down rabbit holes, damaging actions). Priv-esc and lateral movement raise blast radius beyond the single authorized host; scope enforcement must cover pivoting, newly discovered hosts, and credentials.
- Unrestricted shell (D5) is the norm in these benchmarks; ARES must not copy that access model.
- Benchmarks: tiny samples (C1 n=15, C2 n=14, A1 up to 18 scenarios, A2 n=12), vendor-chosen CVEs, version-to-version number drift, run-to-run variance at temperature 0 (D5), gamified CTF hints (D5), and possible training-data contamination for public CVEs (the one-day gap between 87% and 7% could partly reflect memorization; this is my inference, not a paper claim). Use multiple trials and held-out targets.
- Text from targets, advisories, and retrieved exploit entries is untrusted data and a prompt-injection vector (this follows ARES's own rule, not a result from these papers).
- Retrieved exploit code is itself untrusted: execute only inside sandboxes against in-scope targets. Not addressed in most of the papers above.

## G. Gaps and follow-ups

- Not found: a peer-reviewed study of Exploit-DB RAG; a paper on scope-violation rates of pentest agents; the Google OSS-Fuzz-Gen primary sources (B4).
- Manual ResearchRabbit suggestion (optional, interactive only): seed with A1 (2310.11409), C1 (2404.08144) and D1 (PentestGPT), and inspect the citation neighborhood for 2025-2026 follow-ups.
- Full texts were not read; verify numbers before citing in the report.
