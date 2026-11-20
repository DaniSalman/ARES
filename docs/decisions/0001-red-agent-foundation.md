# ADR 0001 — Red-agent foundation

- **Status:** ACCEPTED — Option A (custom ReAct over LiteLLM)
- **Date:** 2026-10-26 (proposed) · 2026-11-20 (accepted)
- **Deciders:** Dani, Ibrahim, Samer
- **Supersedes:** the project-context assumption that the Red agent is built on CAI

## Context

The project context ([`../../ARES-project-context.md`](../../ARES-project-context.md),
§4a) specified building the Red agent **on top of CAI (Cybersecurity AI)** by
Alias Robotics (`pip install cai-framework`), to avoid re-implementing the agent
loop and tool-calling layer, and to inherit its ReAct design + OpenTelemetry /
Phoenix tracing.

An automated research review on **2026-10-26** (see
[`../RESEARCH_FINDINGS.md`](../RESEARCH_FINDINGS.md)) found a blocking problem with
that plan and this ADR records the decision it forces. Those findings came from
an automated web scan; the two load-bearing claims (archival and the unpatched
CVE) were re-verified against primary sources on 2026-11-20 — see
[Verification](#verification-2026-11-20).

## The problem with CAI

1. **Archived / unmaintained.** `aliasrobotics/cai` is archived (last push
   2026-08-22); the repo is read-only and will receive no further fixes. The
   README reportedly points users to a commercial successor ("CSI") and a paid
   model family.
2. **Unpatched vulnerability.** CVE-2026-25130 (GHSA-jfpc-wj3m-qw2m, critical), a
   command injection through argument injection in the `find_file` tool, affects
   `cai-framework` ≤ 0.5.10 and has no patched version. Because the repo is
   archived, it will not be fixed upstream.
   Shipping the graded centerpiece of a *security* project on a framework with a
   known unfixed RCE is a poor look and a real supply-chain risk.
3. **License is not cleanly OSS** (MIT parts + "research use only" proprietary
   additions); `CAI_LICENSE_OFF=1` only skips the license gate and disables the
   proprietary models — leaving the generic LiteLLM backends we can use directly
   without CAI.

## Verification (2026-11-20)

Checked against primary sources by Dani:

| Claim | Source | Result |
|-------|--------|--------|
| CAI is archived | GitHub API, `repos/aliasrobotics/cai` | `archived: true`, last push 2026-08-22, license `NOASSERTION` |
| CVE-2026-25130 is unpatched | GitHub Advisory Database, [GHSA-jfpc-wj3m-qw2m](https://github.com/advisories/GHSA-jfpc-wj3m-qw2m) | severity critical; `cai-framework <= 0.5.10`; no first patched version |
| Strix (Option B) is a live fallback | GitHub API, `repos/usestrix/strix` | not archived, Apache-2.0, last push 2026-11-19 |

The licensing claim (item 3) and the README's pointer to a commercial successor
were not re-checked; they do not change the decision.

## Options

| Option | What | Pros | Cons |
|--------|------|------|------|
| **A. Custom ReAct over LiteLLM** *(recommended)* | A thin, inspectable ReAct loop we own, using LiteLLM (300+/local models) + OpenTelemetry/Phoenix for traces | Full control of trajectory, verdict schema, structured findings — exactly what the course grades; no dead/vulnerable dependency; keeps the open/self-hosted goal | We write and maintain the loop (but it is small, and CAI "merely wrapped" LiteLLM + OTel) |
| **B. Strix** (`usestrix/strix`) | Adopt Strix as the Red foundation | Apache-2.0, actively maintained, PoC-validating (fits our `confirmed` taxonomy), LiteLLM/local models, CI/CD scanning | New dependency to learn; less control than A; verify maturity/fit |
| **C. CAI anyway** | Keep CAI, pinned + sandboxed, accept the risk | Matches the original context verbatim; CAI paper still citable | Archived, unmaintained, unpatched CVE; weakest defensibility to an anti-hype grader |

## Decision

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

- `cai-framework` is **not** added to the install requirements.
- Iteration 1 implements `CustomReActEngine` (Option A). The work is split into
  the model client (LiteLLM), the tool registry, the JSONL trace, and the loop
  itself; see the Red-agent foundation story in the backlog.
- The chosen generator model and a judge model from a different family are
  recorded here once the model-client task lands.
- The eval plan keeps "raw foundation vs. ARES" as a baseline comparison.

## Ratification

Verification and Dani's vote for Option A are on the tracking issue ("Verify CAI
status and ratify ADR 0001"). The ADR is ACCEPTED when the PR that flips this
status is approved by a teammate and merged; an objection there reopens the
decision.
