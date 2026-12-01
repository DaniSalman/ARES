# ARES — Project Context for the Planning Agent

> **What this file is:** full, self-contained context on the ARES project so a planning/coding agent can (1) understand what we're building and why, and (2) lay out GitHub epics, stories, and tickets to start implementation. Treat everything here as ground truth about the project. Where this doc says "scope for the course," prioritize that over the broader startup framing.

---

## 1. One-liner

**ARES (Adversarial Self-Hardening for Application Security)** is an autonomous, dual-agent AI security system: a **Red Team agent** that runs real CLI security tools against a staging target to find and *prove* vulnerabilities, paired with a **Blue Team agent** that reads the attack trace, patches the weakness, and hands it back for re-verification — a continuous exploit → patch → re-test loop.

## 2. Context & constraints

- **Course:** EECE 503P / 798S (Agentic Systems) at AUB. The project is **40% of the course grade**.
- **Team of 3:** Ibrahim Khaled, Dani Salman, Samer Barakat (equal co-owners and co-maintainers).
- **Instructor:** Ammar Mohanna. Known for emphasizing **rigorous agentic evaluation** — judges *trajectory over outcome*, hunts for hidden failure modes, and is **anti-hype / anti-"AI theatre."** He wants **working products that solve a real problem**, not a slide deck. Build decisions and the eval story should be defensible to this bar.
- **Timeline:** poster/pitch checkpoint → semester-long build → final demo. Prioritize a working demoable loop early over an ambitious architecture that doesn't run.
- **Why cybersecurity:** underexplored for agents/GenAI, and teams ship code daily with little real QA/security testing — a genuine gap.

## 3. The problem (motivation)

Traditional pentesting is slow, expensive, and episodic — roughly $20k–$50k+ per engagement, done 1–2× a year — while code ships daily, leaving long windows of undetected risk. Existing DAST/SAST scanners have high false-positive rates and lack the contextual reasoning to **chain** vulnerabilities the way a real attacker does. ARES aims to make active security validation continuous and contextual.

## 4. How it works (target architecture)

1. **Target provisioning** — connect a staging env / API / sandboxed build as the authorized target.
2. **Adversarial loop (Red)** — Red agent probes the attack surface, reasons about findings, attempts a benign proof-of-concept, and on success emits a **reproduction vector**.
3. **Automated defense (Blue)** — Blue agent ingests the attack trace, localizes the weak code/config, and drafts a fix (code patch / infra change / WAF-SIEM rule) as an actionable PR.
4. **Verification** — Red agent re-tests the patched build to confirm the vuln is closed without regressions.

**Key differentiators (how to position it):**
- **Tool-orchestrated AI** — the LLM is the reasoning brain that *drives verified tools* (Nmap, Metasploit, fuzzers), not a text generator asserting vulns. Confirmation requires an actual PoC with an observable side effect, not an LLM claim.
- **Dynamic, not static** — proves exploitability against a *running* system, then patches and re-tests. (Contrast: Cloudflare's `security-audit-skill` is static white-box review that only reports. Position ARES as the complementary dynamic exploit-and-fix layer; borrow its `confirmed / needs_validation / rejected` verdict structure and schema-validated findings for eval rigor.)
- **Continuous DevSecOps** — fits CI/CD instead of periodic third-party audits.
- **Open-weight models, framed correctly** — host open-weight models for **deterministic, inspectable tool-calling and no external API dependency** on security-sensitive operations. **Do NOT frame this as "avoiding policy refusals"** — that reads as a red flag. The real point is control and inspectability.

## 4a. The Red agent is built on CAI (don't build the offensive agent from scratch)

The ARES **Red agent is implemented on top of CAI (Cybersecurity AI)** — the open-source, agent-based cybersecurity framework by Alias Robotics. We use CAI as the foundation for the offensive side rather than writing an agent loop and tool-calling layer ourselves.

- **What it is:** a lightweight, open-source framework (MIT/research-free) for building AI-powered offensive *and* defensive security automation. Agent-centric design using the **ReAct (Reasoning + Action)** model; agents call **Tools** (command execution, web search, code analysis, custom Python fns); supports **Handoffs** (delegate to specialized agents) and **Patterns** (Swarm, Hierarchical, Chain-of-Thought). 300+ model backends (OpenAI, Anthropic, DeepSeek, Ollama, etc.), so it fits our open-weight/self-hosted plan. Built-in **observability/tracing** (OpenTelemetry / Phoenix) — which directly serves Mohanna's trajectory-over-outcome evaluation bar.
- **Install:** `pip install cai-framework` (Python 3.12, Git). Can run in pure open-source mode without an Alias license key via `CAI_LICENSE_OFF=1` (note: that bypasses the license gate only, not access to Alias-hosted models — use our own/open-weight models).
- **Technical report (cite in the writeup):** *CAI: An Open, Bug Bounty-Ready Cybersecurity AI* (arXiv:2504.06017). Credible provenance: CAI has placed at or near the top against human teams in CTFs, and its "Retester" agent reportedly inspired HackerOne's production dedup agent.
- **What this changes for ARES:**
  - **Don't reinvent the Red loop.** The recon → interpret → next-tool → assess-exploitability trace, tool wiring, and tracing come from CAI. Our work is *configuring* CAI agents for our scope, our target, and our confirmation rule — not building an agent framework.
  - **Our scope/sandbox allowlist still wraps CAI's tool layer.** CAI gives the agent real command execution; the structural allowlist (§6) must sit in front of that so the agent can't act outside the authorized target.
  - **Blue agent:** CAI supports defensive agents too, so evaluate using CAI for the Blue side as well vs. a simpler custom loop — but the Blue agent (patch generation + re-verify) is lower-risk to build ourselves if CAI's defensive patterns don't fit cleanly.
  - **Positioning for the poster:** "we built on CAI, the de-facto open AI-security framework" is a *strength* (standing on credible infra, time spent on the novel part) — our contribution is the **closed exploit→patch→re-test loop with PoC-grounded confirmation**, not another pentest agent. Can also use raw CAI as a **baseline** to show what ARES adds (the Blue side + verified-fix loop) that CAI alone doesn't.

## 5. Scope for the course (build THIS, not the full startup)

The full vision below (§8) is the pitch. The **actual build target** is a narrow, complete, demoable slice:

- **One Red agent + one Blue agent**, each an internal reasoning *loop* — **not** a multi-hop chain of specialized sub-agents. (Multi-agent handoffs are where the time goes: schema mismatches, lost context, silent chain failures. Avoid for v1.)
- Red: single CAI-based agent (see §4a) with tool access (nmap, a scanner, maybe a fuzzer) reasoning step-by-step — recon → interpret → next tool → assess exploitability — as one continuous trace. Configure CAI; don't rebuild the loop.
- Blue: reads the trace → localizes the vulnerable code/config → proposes a diff-level patch → hands back for re-verification.
- **Target:** a deliberately vulnerable app (DVWA, OWASP Juice Shop, or WebGoat) or our own ClassMate deployment stood up in a sandbox.
- **Exploit classes for v1:** pick one or two well-understood classes (e.g. **SSRF or IDOR**) rather than trying to cover everything.
- **Stretch goal (v2, frame explicitly as such):** split the Red loop into specialized agents (recon/discovery + exploitation-assessment) and/or a multi-agent Blue pipeline. Presenting this as a deliberate stretch goal plays *well* — it shows you understand the working-demo-vs-ambition tradeoff.

## 6. The hard problems (these are the real engineering contributions)

- **Vuln confirmation vs. hallucination** — the single hardest and most valuable problem. Require an executed PoC with an observable side effect before marking "confirmed." This is likely the best thesis-grade contribution.
- **Scope / sandbox enforcement** — guarantee the agent cannot wander outside the authorized target. Make it **structural, not just prompted**: a hard-coded allowlist of target hosts/IPs enforced at the **tool-calling layer** *before* anything reaches the model. Doubles as both safety and a strong "we thought about this" answer.
- **LLM-as-judge reliability** — if Blue (or any evaluator layer) uses an LLM to judge "is this vuln real?" / "did this patch fix it?", that's a documented reliability risk, especially if the same model family generates and judges. Mitigation: **force chain-of-thought before the verdict.** Citations: *Panickssery et al., "LLM Evaluators Recognize and Favor Their Own Generations"* (NeurIPS 2024); *Chen et al., "Do LLM Evaluators Prefer Themselves for a Reason?"* (arXiv 2025). Use these to justify the CoT-before-verdict design decision in the report.
- **Authorization as a first-class artifact** — keep a written **rules-of-engagement / scope-of-work doc** (target = our own app or a vulnerable practice app, dates, authorized-by). Restate authorization + scope at the top of *every* agent prompt, not just once (context gets lost in long tool-use chains). This is standard real pentest practice, not academic theater, and Mohanna will want to see it.

## 7. Evaluation (plan it early — this is what Mohanna grades)

- Use a **fixed set of seeded/known vulnerabilities** (planted CVEs, or WebGoat's known-flaw list) so results are a real number: "found X/Y injected vulns, patched X/Y without regression."
- Measure **trajectory**, not just outcome: did the agent reason correctly, or get the right answer for the wrong reason?
- Adopt the `confirmed / needs_validation / rejected` verdict taxonomy and schema-validated structured findings for every reported vuln.

## 8. Startup framing (context/motivation only — NOT the build)

Treat as the "why this matters" narrative, not work to implement this semester:
- **ICP:** high-growth SaaS / fintech / mid-market eng teams ($5M–$50M ARR) needing SOC 2 / ISO 27001 compliance without a full-time offensive security team.
- **Model:** SaaS subscription tiered by repos/endpoints monitored and simulation frequency/depth.

---

## 9. How we run the project (process the agent must set up and enforce)

This is the part the planning agent should operationalize. Two decisions below: **where work lives** and **spec-driven development**.

### 9.1 Project management: GitHub Projects (org) + OpenSpec — recommendation

**Recommendation: keep everything on GitHub (org-level GitHub Projects). Do not add Jira.** Reasoning:

- The single most important requirement is **linking PRs ↔ issues**. GitHub does this *natively*: a PR that says `Closes #123` auto-links and auto-closes the issue on merge, and the issue timeline shows the linked PR, commits, and reviews. Jira ↔ GitHub needs a connector and still can't match the tightness of native linking. Splitting bugs on GitHub and epics on Jira **breaks the exact link we care about most** — an epic in Jira can't cleanly auto-link to a PR in GitHub.
- An **agent contributing code reads GitHub directly.** Issues, labels, PRs, and review comments are all in one API the agent already operates in. Two systems = the agent has to reconcile two sources of truth; that's friction and context loss, the opposite of the goal.
- GitHub Projects (the new Projects, org-level) already supports **epics → stories → tasks** via issue types, sub-issues / issue hierarchy, custom fields (status, priority, size, sprint/iteration), and board/table/roadmap views. That covers what we'd go to Jira for.
- For a 3-person course project, a second tool is overhead with no payoff. Jira earns its keep at org scale with non-engineering stakeholders — not here.

**So:** one org, one GitHub Project. Use **issue types / sub-issues** to model the hierarchy:
- **Epic** = a large capability (e.g. "Red agent core loop", "Blue agent patch generation", "Scope enforcement & sandbox", "Evaluation harness").
- **Story** = a user-visible slice under an epic (e.g. "Red agent runs nmap and parses results into structured findings").
- **Task / Bug** = concrete implementable unit, each closeable by one PR.
- Custom fields: `Status`, `Priority`, `Size`, `Area` (red/blue/infra/eval), `Iteration`.
- **Every bug/task issue must be written so an agent can act on it without reading the whole codebase** — see the AGENTS.md bug-filing contract in §9.3.

*(Only reconsider Jira if a non-engineering stakeholder needs reporting GitHub can't give — not the case for this course.)*

### 9.2 OpenSpec (mandatory for the team)

We are enforcing **OpenSpec** (spec-driven development) so we build what we actually intend, and so context stays managed across agents and teammates. OpenSpec adds a lightweight spec layer: **you agree on what to build before any code is written.**

- **Tool:** `@fission-ai/openspec` (the canonical OpenSpec; MIT, actively maintained). Requires Node.js ≥ 20.19.
- **Install & init:**
  ```
  npm install -g @fission-ai/openspec@latest
  openspec init        # scaffolds the openspec/ folder and AI-tool command files
  ```
- **Core workflow (three moves):**
  1. **Propose** — agent/author drafts a change under `openspec/changes/<change-name>/` containing `proposal.md`, `tasks.md`, and spec deltas. (Slash command: `/openspec:proposal` in Claude Code; canonical form `/opsx:propose`.)
  2. **Apply** — once the spec is agreed, implement against it (`/openspec:apply`). Code follows the spec, not vibes.
  3. **Archive** — when done, fold the change into the living spec and archive it (`/openspec:archive`), keeping a full history.
- **Validate/review:** `openspec validate <change>` and `openspec show <change>`.
- **Where specs live:** the `openspec/` folder is **committed to the repo** — it's the shared single source of truth for requirements, versioned alongside code. Every teammate and every agent reads the same specs.
- **Rule for the team:** no non-trivial feature gets coded before it has an OpenSpec proposal that's been reviewed. Context hygiene matters — OpenSpec works best with a clean context window and high-reasoning models.

### 9.3 AGENTS.md — shared contract for all devs/agents

Create an `AGENTS.md` at the repo root, shared by every human and agent contributor, so task-filing and bug-filing are consistent and agent-legible. It should define:

- **Bug-filing format** — every bug issue must include: a one-line summary; exact reproduction steps / the attack vector that triggered it; expected vs. actual; the relevant file(s)/component and, if known, the suspect function; severity; and any log/trace excerpt. Goal: an agent picking up the bug understands it fast **without reading the whole codebase.**
- **PR ↔ issue linking rule** — every PR must reference its issue with a closing keyword (`Closes #N`), and every bug must end up with a linked fixing PR.
- **OpenSpec rule** — features start as an OpenSpec proposal; link the change name in the issue.
- **Labels & conventions** — `area:red`, `area:blue`, `area:infra`, `area:eval`, `type:bug`, `type:story`, `type:epic`, severity labels, etc.
- **Definition of done** — code + spec archived + tests/eval updated + PR linked and merged.

---

## 10. What the planning agent should produce

1. A **GitHub org Project** structured as epics → stories → tasks with the fields in §9.1.
2. A starter set of **epics** covering: CAI setup & Red-agent configuration (§4a), Blue agent loop, scope/sandbox enforcement wrapping CAI's tool layer, tool integration (nmap/scanner/fuzzer), vuln-confirmation mechanism, evaluation harness (incl. CAI-as-baseline comparison), and project infra (repo, CI, OpenSpec init, AGENTS.md).
3. **Stories and tasks** under each epic, scoped so each task is closeable by a single PR, written in the AGENTS.md agent-legible format.
4. **`AGENTS.md`** and **OpenSpec** initialized in the repo, with the bug-filing and PR-linking contracts in place.
5. A realistic **iteration plan** aimed at a working one-Red/one-Blue demoable loop first (SSRF or IDOR against a vulnerable target), with the multi-agent split as a labeled stretch epic.

---

## 11. Related internal references (in our notes, for cross-linking)
- `ClassMate` — our full-stack course platform; a candidate real target to pentest.
- `ratesis.com` — prior pentesting notes.
- EECE 503P petition — course enrollment context.
