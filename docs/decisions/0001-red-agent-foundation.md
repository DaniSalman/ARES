# ADR 0001 — Red-agent foundation

- **Status:** ACCEPTED — **Option C (CAI), in the form "our augmented CAI"**, ratified
  2026-12-04 by Ibrahim (maintainer). See the **Ratification addendum** at the end.
  This **amends ADR-0013 and ADR-0014** (which chose inherit-CAI-ideas + the OpenAI
  Agents SDK) on the *foundation* question; flagged for Dani's awareness.
- **Date:** 2026-10-26 (proposed) · 2026-12-04 (ratified)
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

- ~~`cai-framework` is **not** added to install requirements until/unless the team
  explicitly ratifies Option C.~~ **Superseded by the Ratification addendum (2026-12-04):
  Option C ratified; `cai-framework` (git-pinned to the archived 1.1.5 snapshot) is now
  an install requirement.**
- ~~Iteration 1 implements `CustomReActEngine` (Option A).~~ The Red agent is
  `ares.red.cai_engine.CaiRedEngine` (CAI `redteam_agent` + ARES `exploit_sqli`).
- The eval plan keeps "raw foundation vs. ARES" as a baseline comparison.

## To ratify

Team: confirm A, B, or C in a short comment on the tracking issue
(**epic: Red-agent foundation**) and flip this ADR's status to ACCEPTED. **Also
re-verify the CAI archival/CVE claims against primary sources first.**

---

## Ratification addendum — 2026-12-04 (Option C, "our augmented CAI")

**Decision.** Ibrahim (maintainer) ratifies **Option C**: the Red agent is built on
**`cai-framework`** (the `redteam_agent` loop + tool-calling layer) **plus ARES's own
augmentation** — a first-class `exploit_sqli` tool (a loopback-guarded, read-only sqlmap
wrapper) and targeting/forced-use directives. This is implemented as
`ares.red.cai_engine.CaiRedEngine` behind the existing `RedEngine` seam and always runs
inside the scope guard.

**Why, despite the Option-A recommendation above.** A head-to-head evaluation (OWASP Juice
Shop + crAPI, blind, scored CONFIRMED only on an executed PoC with an observable side
effect per CLAUDE.md rule #2) showed the CAI-based agent discovering and confirming a broad
set of vulnerability classes, and our augmentation confirmed a SQLi case end-to-end that the
stock loop could only detect. The maintainer's call is to ship the proven agent rather than
re-derive the loop. The CAI paper (arXiv:2504.06017) is cited as prior art.

**What this amends.** ADR-0013 (inherit CAI's *ideas* only) and ADR-0014 (OpenAI Agents SDK
substrate) were accepted by Dani on 2026-11-22. This addendum supersedes them **for the
foundation/substrate question only** — we now take `cai-framework` as a dependency rather
than re-implementing. The `SdkRedEngine` work on `feat/red-agent-sdk-loop` is retained as a
documented alternative and is **not** deleted. **Flagged for Dani** (equal co-maintainer) to
review, since this reverses their accepted decisions.

**Supply-chain handling (no workarounds).**
- **Pin (git, not PyPI):** the evaluated version, **1.1.5**, is the upstream repo's *final
  archival snapshot* (`aliasrobotics/cai` @ `6dc79257777f5f1c9500b4d2319935d34a47412e`,
  commit message "CAI v1.1.5 — final archival snapshot") and was **never published to
  PyPI**. So we depend on it by exact git commit:
  `cai-framework @ git+https://github.com/aliasrobotics/cai.git@6dc7925…`. This is
  reproducible and honest — not a non-existent `==1.1.5` PyPI pin, and not an older
  CVE-affected PyPI release we never validated.
- **CVE:** the command-injection advisory (CVE-2026-25130 / GHSA-jfpc-wj3m-qw2m) is reported
  against the tool layer at **versions ≤ 0.5.10**. Our snapshot (1.1.5) is **above** that
  range, so the specific CVE likely does not apply — **re-verify against primary sources**
  before relying on that (per the caveat above). Independently, upstream is archived (no
  future fixes).
- **Containment:** CAI only ever runs loopback-only (ARES RoE allowlist), inside ARES's
  `GuardedRunner`; the `exploit_sqli` wrapper additionally refuses non-loopback hosts and
  never emits dangerous sqlmap switches.
- **CI reality (flagged, needs a team call):** `pip-audit` resolves advisories by PyPI
  name+version; it **cannot audit a git dependency** and under `--strict` reports it as
  "could not be audited" → the `pip-audit` job will fail. The legitimate fix is a
  **documented, scoped exclusion** of just `cai-framework` from the audited requirements
  (with an inline comment citing this ADR), leaving every other dependency strictly
  audited — never `--strict` off or a global ignore. Not applied yet, pending review.
  `trivy fs` scans source, not Python deps, so it is unaffected by this.

**License.** We depend on `cai-framework` via pip (we do **not** vendor its proprietary
`tools/`/`prompts/` sources into this repo). Use is confined to this course project (EECE
503P, AUB). Re-confirm the license terms permit course/research use before any public release.
