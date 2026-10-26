# Research findings — stack review (2026-10-26)

> **Provenance & health warning.** This is the output of an **automated research
> agent** run on 2026-10-26 to sanity-check the planned ARES stack against what is
> currently available. Several figures (star counts, download stats, some arXiv
> IDs — especially 2026 ones) came from vendor-adjacent blogs and automated
> lookups and **must be verified against primary sources before anyone cites them
> or treats them as final.** The GitHub/PyPI facts and the central claims below
> are load-bearing enough to act on now (they drive [ADR 0001](decisions/0001-red-agent-foundation.md)),
> but confirm before putting any of this in the final writeup.

## Bottom line

The plan is **mostly sound, but its single most important dependency failed
verification:** the proposed Red-agent foundation, **CAI, appears archived
(~Aug 2026), unmaintained, and carrying an unpatched command-injection CVE.**
Recommendation: **pivot the Red agent off CAI** — either a thin custom ReAct
harness over LiteLLM (best for an agentic-systems grade) or Strix — and keep the
rest of the stack with minor refinements.

## 1. CAI (Cybersecurity AI) — RED FLAG

- Reported **archived** (`aliasrobotics/CAI`, ~Aug 2026), read-only, ~9.8k stars,
  license "Other" (NOASSERTION). README points to a commercial successor ("CSI").
- Last OSS release **0.5.10 (Dec 2025)** on PyPI (`cai-framework`); pro builds
  paywalled.
- **CVE-2026-25130** — command injection in a CAI tool (`find_file`), affects
  `cai-framework ≤ 0.5.10`; won't be patched (repo archived). Exploit-DB #52530.
- License: MIT parts + "research use only" proprietary additions — not cleanly
  OSS. `CAI_LICENSE_OFF=1` only skips the license gate and disables proprietary
  models.
- 300+ backends via LiteLLM — real, and reusable **without** CAI.
- Paper **arXiv:2504.06017** is valid and still citable as prior art.

→ Drives [ADR 0001](decisions/0001-red-agent-foundation.md).

## 2. Alternative Red-agent foundations (ranked for ARES)

1. **Strix** (`usestrix/strix`) — Apache-2.0, actively developed, agents validate
   findings with **PoC exploits** (fits our `confirmed` taxonomy), LiteLLM/local
   models, Docker, CI/CD + per-PR scanning. Strongest off-the-shelf drop-in.
2. **Custom ReAct over LiteLLM** *(recommended for this course)* — thin,
   inspectable loop we own; full control of trajectory + verdict schema +
   structured findings; keeps the open/self-hosted goal; no dead dependency.
3. **PentestGPT** — LLM-assisted, human-in-the-loop; conceptual baseline/citation.
4. **HackingBuddyGPT** — academic/PoC-grade; baseline only.
5. **Vulnhuntr** (Protect AI, Apache-2.0) — *static* Python source analysis;
   complements a dynamic Red agent only if we add a white-box dimension.
6. **XBOW** — commercial/closed; great motivation/citation, not a dependency.
7. **PentAGI** — OSS multi-agent reference architecture worth a look for v2.
8. Google **Big Sleep / Project Naptime**, Microsoft work — research, cite as
   context only.

## 3. OpenSpec — keep it

`Fission-AI/OpenSpec`, MIT, active, change-centric, lightweight, works with Claude
Code via `.agents/skills`. Good fit for a small Claude-driven team. Main
alternative is **GitHub Spec Kit** (heavier, GitHub-native); **AWS Kiro** and
**Tessl** are less suitable (lock-in / commercial / unproven).

## 4. GitHub Projects — keep it

Native hierarchy is current and sufficient: **sub-issues GA (Apr 2025)**, issue
**types** org-level, **dependencies** + sub-issue/type management in **`gh` CLI
2.94.0+ (Jun 2026)**. PR↔issue auto-linking unchanged. No reason to add Jira.
→ [ADR 0002](decisions/0002-github-not-jira.md).

## 5. Evaluation — add an external benchmark slice

Keep the seeded-vuln set as primary, but add external validity:
- **AutoPenBench** — 33 vulnerable Docker containers, built for automated
  pentesting; closest fit. *(primary external slice)*
- **Cybench** — 40 CTF tasks with **subtasks**; great trajectory-scoring prior art.
- **NYU CTF Bench**, **CyberSecEval 4** — cite for breadth.
→ Reflected in [`EVALUATION.md`](EVALUATION.md).

## 6. Vulnerable target — Juice Shop

**OWASP Juice Shop** is the cleanest for SSRF + IDOR: native A10 SSRF + A01
broken-access-control challenges, a machine-readable **`/api/Challenges`** endpoint
(live solved/unsolved JSON = automated ground truth), and a **DB that resets on
every startup** (reproducible runs; pin the image). DVWA lacks native SSRF;
WebGoat is less convenient to score programmatically.
→ Reflected in [`RULES_OF_ENGAGEMENT.md`](RULES_OF_ENGAGEMENT.md) and
[`EVALUATION.md`](EVALUATION.md).

## 7. Judge-paper citations — tighten

- Panickssery et al., NeurIPS 2024 (**arXiv:2404.13076**) — solid, keep.
- Disambiguate "Chen 2025" → Wei-Lin Chen et al. (**arXiv:2504.03846**), "Do LLM
  Evaluators Prefer Themselves for a Reason?" (long CoT reduces harmful
  self-preference).
- Add the honest counterpoint: a 2026 critique (**arXiv:2601.22548**) finds the
  CoT benefit inconsistent across model families — cite it so CoT is presented as
  *a* mitigation, not a silver bullet. Pair CoT with a cross-family judge + PoC
  grounding.
→ Reflected in [`EVALUATION.md`](EVALUATION.md) §4. **Verify the 2026 ID.**

## Ranked recommendations

1. **Drop CAI as a runtime dependency (critical).** → ADR 0001. Prefer custom
   ReAct over LiteLLM; Strix as fallback; cite CAI paper as prior art.
2. **Add an established benchmark slice (high).** AutoPenBench / Cybench subtasks.
3. **Commit to Juice Shop + `/api/Challenges` (high).** Pin version; rely on DB
   reset.
4. **Tighten judge citations (medium).** Disambiguate + add the critique.
5. **Keep OpenSpec, GitHub Projects, LiteLLM/local models (confirm).**

## Key sources (verify)

- CAI: github.com/aliasrobotics/CAI · pypi.org/project/cai-framework · exploit-db.com/exploits/52530
- Strix: github.com/usestrix/strix · Vulnhuntr: github.com/protectai/vulnhuntr · XBOW: xbow.com
- OpenSpec: github.com/Fission-AI/OpenSpec
- `gh` CLI hierarchy: github.blog/changelog/2026-06-10-manage-sub-issues-types-and-dependencies-from-github-cli
- Cybench: arxiv.org/html/2408.08926v2
- Juice Shop: pwning.owasp-juice.shop
- Judge papers: arXiv:2404.13076 · arXiv:2504.03846 · arXiv:2601.22548 (verify) · CAI: arXiv:2504.06017
