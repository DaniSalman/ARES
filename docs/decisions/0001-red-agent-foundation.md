# ADR 0001 — Red-agent foundation

- **Status:** PROPOSED — awaiting team ratification (blocks Iteration 1)
- **Date:** 2026-10-26
- **Deciders:** Ibrahim, Dani, Samer
- **Supersedes:** the project-context assumption that the Red agent is built on CAI

## Context

The project context ([`../../ARES-project-context.md`](../../ARES-project-context.md),
§4a) specified building the Red agent **on top of CAI (Cybersecurity AI)** by
Alias Robotics (`pip install cai-framework`), to avoid re-implementing the agent
loop and tool-calling layer, and to inherit its ReAct design + OpenTelemetry /
Phoenix tracing.

An automated research review on **2026-10-26** (see
[`../RESEARCH_FINDINGS.md`](../RESEARCH_FINDINGS.md)) found a blocking problem with
that plan and this ADR records the decision it forces. **The findings below were
produced by an automated web scan and must be re-verified by a human before being
treated as final or cited** — but they are serious enough to gate the decision.

## The problem with CAI (as reported, to verify)

1. **Archived / unmaintained.** `aliasrobotics/CAI` appears to have been archived
   (~Aug 2026); the repo is read-only and will receive no further fixes. The
   README reportedly points users to a commercial successor ("CSI") and a paid
   model family.
2. **Unpatched vulnerability.** A command-injection CVE (reported as
   CVE-2026-25130) affects the public `cai-framework` line (≤ 0.5.10) via a tool
   function, and — because the repo is archived — will not be fixed upstream.
   Shipping the graded centerpiece of a *security* project on a framework with a
   known unfixed RCE is a poor look and a real supply-chain risk.
3. **License is not cleanly OSS** (MIT parts + "research use only" proprietary
   additions); `CAI_LICENSE_OFF=1` only skips the license gate and disables the
   proprietary models — leaving the generic LiteLLM backends we can use directly
   without CAI.

## Options

| Option | What | Pros | Cons |
|--------|------|------|------|
| **A. Custom ReAct over LiteLLM** *(recommended)* | A thin, inspectable ReAct loop we own, using LiteLLM (300+/local models) + OpenTelemetry/Phoenix for traces | Full control of trajectory, verdict schema, structured findings — exactly what the course grades; no dead/vulnerable dependency; keeps the open/self-hosted goal | We write and maintain the loop (but it is small, and CAI "merely wrapped" LiteLLM + OTel) |
| **B. Strix** (`usestrix/strix`) | Adopt Strix as the Red foundation | Apache-2.0, actively maintained, PoC-validating (fits our `confirmed` taxonomy), LiteLLM/local models, CI/CD scanning | New dependency to learn; less control than A; verify maturity/fit |
| **C. CAI anyway** | Keep CAI, pinned + sandboxed, accept the risk | Matches the original context verbatim; CAI paper still citable | Archived, unmaintained, unpatched CVE; weakest defensibility to an anti-hype grader |

## Recommendation

**Option A (custom ReAct over LiteLLM), with the CAI paper (arXiv:2504.06017)
cited as prior art and raw Strix/CAI optionally used as an evaluation baseline.**
For an *Agentic Systems* course graded on trajectory and inspectability, owning a
small, auditable loop is a feature, not a cost — and it removes the archived /
CVE / licensing problems entirely. Strix (Option B) is the fallback if we want an
off-the-shelf foundation.

Either way, the Red agent is implemented behind the `RedEngine` interface
([`../../src/ares/red/engine.py`](../../src/ares/red/engine.py)) and always runs
**inside the scope guard** — so this decision is reversible and does not block the
rest of the system.

## Consequences

- `cai-framework` is **not** added to install requirements until/unless the team
  explicitly ratifies Option C.
- Iteration 1 implements `CustomReActEngine` (Option A) unless the team chooses
  otherwise at ratification.
- The eval plan keeps "raw foundation vs. ARES" as a baseline comparison.

## To ratify

Team: confirm A, B, or C in a short comment on the tracking issue
(**epic: Red-agent foundation**) and flip this ADR's status to ACCEPTED. **Also
re-verify the CAI archival/CVE claims against primary sources first.**
