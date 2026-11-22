---
kind: reference
title: "CAI — the planned foundation we moved off; now cited prior art"
updated: "2026-11-20"
verified: "2026-11-20 (GitHub API + GitHub Advisory DB)"
sources:
  - https://github.com/aliasrobotics/cai
  - https://github.com/advisories/GHSA-jfpc-wj3m-qw2m
  - https://pinzger.github.io/papers/Vilches2025-CAI-tr.pdf  # CAI tech report, arXiv:2504.06017
---

# CAI (Cybersecurity AI)

> Reference / landscape note. The story of how CAI went from "the Red agent" to
> cited prior art, and where it stands now. Feeds
> [ADR-0001](../decisions/0001-red-agent-foundation.md).

## It was the plan — that memory is correct

ARES originally specified the Red agent **on top of CAI**. From
`ARES-project-context.md` §4a: *"The ARES Red agent is implemented on top of CAI …
we use CAI as the foundation for the offensive side rather than writing an agent
loop and tool-calling layer ourselves,"* and "don't reinvent the Red loop."
`openspec/config.yaml` **still** carries that as a hard rule today (a line to
neutralize when the foundation is settled). So CAI wasn't minor — it was going to
*be* the Red agent.

## What RvB (the anchor paper) did with it

RvB built its Red team **on CAI** — a Planner → Executor → Reporter loop given
**Bash + MCP**, attacking a running PHP web app (Pharmacy Management System) in
Docker. So CAI is the conceptual ancestor of ARES's whole approach, through RvB.

## Why we moved off it — the timeline

1. **Project start:** CAI = the Red foundation (canonical).
2. **2026-10-26** (repo scaffolding, before this session): an automated research
   review flagged CAI as archived + carrying an unpatched CVE, and wrote
   `docs/RESEARCH_FINDINGS.md` and ADR-0001 proposing a pivot — left **PROPOSED**,
   explicitly "re-verify against primary sources."
3. **2026-11-20** (this session): re-verified against primary sources —
   - **Archived:** GitHub API `aliasrobotics/cai` `archived: true`, last push
     **2026-08-22**. Read-only; no upstream fixes, ever.
   - **Unpatched critical CVE:** CVE-2026-25130 = **GHSA-jfpc-wj3m-qw2m**,
     severity **critical**, command injection in CAI's own `find_file` agent tool,
     `cai-framework ≤ 0.5.10`, **no patched version**. (At least one more
     tool-injection issue of the same flavor is reported in blogs; this is the one
     verified in GitHub's advisory DB.)

## Why that rules it out as a dependency

The security centerpiece of a *security* project would ship on a frozen framework
with an unpatched critical RCE in one of its own tools. For an anti-hype grader
hunting failure modes, that is indefensible. Not "CAI is bad" — "CAI is abandoned
and unsafe to build on now."

## Where CAI still belongs

- **Design reference (decided — [ADR-0013](../decisions/0013-inherit-cai-ideas.md)):**
  we deliberately inherit CAI's *ideas* — its red-team/bug-bounty personas and its
  ATT&CK-style tool roster and how the tools relate — as cited reference for ARES's
  own prompts (#59) and tool set (#60). Ideas re-expressed in our own words/code; no
  proprietary text or code copied.
- **Cited prior art:** the CAI technical report (arXiv:2504.06017).
- **RvB's basis:** what the anchor paper built its Red team on.
- **The writeup narrative:** "what the field used, what RvB used, and what we
  deliberately moved off because it's archived and vulnerable" — a strength.
- **Baseline:** weak / skip. Running an archived tool with a known RCE is awkward;
  the FSE-2025 study already shows CAI underperforms on web CVEs. Prefer an
  ablation (ARES minus the Blue/verifier loop) or [Strix](strix.md) as the
  baseline.

**Net:** gone from the code, not from the story. Do **not** add `cai-framework`
to install requirements.

## Links

- Decisions: [ADR-0001 foundation](../decisions/0001-red-agent-foundation.md) · [ADR-0013 inherit CAI ideas](../decisions/0013-inherit-cai-ideas.md)
- Related reference: [Strix](strix.md)
- In-repo: `docs/RESEARCH_FINDINGS.md`, `ARES-project-context.md` §4a, `openspec/config.yaml`
