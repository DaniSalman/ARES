---
id: ADR-0018
title: "Contact-evidence ladder: how the Red loop earns an anchor"
status: proposed
date: "2026-11-30"
deciders: []
area: [red]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0018 — Contact-evidence ladder

> **Status: proposed.** Per [CLAUDE.md](../../CLAUDE.md) rule 3 this records the decision and
> alternatives and recommends an option; it is **not ratified**. It lands as a specs-first
> OpenSpec change (`red-contact-evidence`) on a **draft** PR that stays unmerged until this ADR
> is accepted, a teammate reviews, and the end-to-end audit passes on a live run.

> **Builds on** [ADR-0016](0016-artex-asset-graph-in-loop.md) (the asset layer) and
> [ADR-0017](0017-live-red-graph-viewer.md) (the viewer). It does not change the confirmer, the
> verdict taxonomy, or scope enforcement.

## Decision point

The hybrid cannot be honestly benchmarked yet. The recorder registers URL mentions but **leaves
anchors empty by design** — its comment: *"the runner does not attest which endpoints it
reached"* — so tested-coverage is always 0 on a live run, and the asset spec's "automatic
anchoring" is unmet. The readiness review
([ares-hybrid-readiness.html](../research/ares-hybrid-readiness.html) §1) calls this the blocker:
*a process exit status and a URL in text cannot establish that an endpoint was reached.*

**How should the loop earn an anchor, so coverage is trustworthy?** The project owner framed the
answer as a graded ladder of evidence: *"a URL was mentioned, an exchange with that endpoint was
recorded, and the required effect was verified."*

- **Tier 1 — mentioned:** a URL appeared in a probe → discovered, not anchored.
- **Tier 2 — reached:** a request/response exchange was recorded → the fact is anchored.
- **Tier 3 — effect-verified:** the confirmer verified the side effect → the finding is anchored.

## DP1 — The attestation mechanism (how an exchange is recorded)

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **A. Typed `http_request(method,url,identity)` tool** — `ScopeGuard` + `httpx` (the confirmer's exact path), structured exchange, credential injected by label | the recorded exchange is ground truth; scope-checkable at the exact URL; credentials never reach the model (also closes the redaction-vs-context tension); the same exchange feeds Tier-3 | a new tool; the agent must use it (not curl) to earn a "reached" | **Recommended** |
| B. Parse `curl -i` output | no new tool | relies on the agent adding `-i`; parsing arbitrary stdout is the "URL-in-text" unreliability we are removing | Rejected |
| C. Runner-captured HTTP | plain curl works | teaching the shell runner to reconstruct an HTTP exchange is more infra than reusing the confirmer's client | Rejected for v1 |

## DP2 — How the tiers are represented

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **A. Derive from the anchored node kind** — reached = a `fact` anchor, effect-verified = a `confirmed` `finding` anchor | no schema column; the node's kind/verdict *is* the tier; one source of truth; stays run-scoped | coverage queries read node kind/verdict | **Recommended** |
| B. Add an `evidence` column to `exploration_anchors` | explicit | redundant with the node kind; a second source of truth to sync | Rejected |

## Benchmark needed?

**Yes, as the point of this work.** The signal is that a recon-blind run now reports **non-zero
`reached`** coverage (endpoints actually exchanged with), and — once the confirmer is tuned —
non-zero **effect-verified**. Until then coverage was structurally 0 and un-benchmarkable.

## Decision (proposed)

**DP1-A (typed `http_request` tool) + DP2-A (tiers derived from the anchored node kind).**
`run_command` stays Tier-1 mentions; the HTTP tool records exchanges (Tier-2 anchors);
the confirmer anchors confirmed findings (Tier-3). Scope enforcement unchanged; credentials
injected by label and never surfaced. Awaiting ratification.

## Consequences

- A new `http_tool.py`, an `http_request` SDK tool, recorder tier logic, a three-tier
  `Store.coverage`, and tiered digest/viewer. Lands as the `red-contact-evidence` OpenSpec change
  on a draft PR, stacked on the asset-graph work.
- **Review hardening (2026-11-30).** `reached` is **fact-anchored only** (a recorded exchange);
  when the confirmer verifies an endpoint the recorder also writes a reached fact, so
  `effect_verified ⊆ reached`. The confirmer gained an **unauthenticated negative control**: a
  shared *public* object (both identities and an anonymous request see the same thing) no longer
  confirms — only a *protected* outcome does (prevents a false Tier 3 / inflated solve rate).
  `http_request` is **read-only by default** (GET/HEAD/OPTIONS; writes refused, RoE §4), and the
  CLI briefing is **label-only** (no raw token reaches the model).
- The graph DB remains a **sensitive artifact** (the finding payload holds replay credentials even
  though the viewer projection is redacted) — documented, not yet encrypted (separate change).
- **Revisit if:** a typed HTTP tool proves too restrictive for real recon (reconsider
  runner-captured HTTP), or tiers need to distinguish more than three levels.

## Links

- Readiness review: [ares-hybrid-readiness.html](../research/ares-hybrid-readiness.html)
- Confirmer (Tier-3 + the reused HTTP primitive): [confirm.py](../../src/ares/red/confirm.py)
- Builds on: [ADR-0016](0016-artex-asset-graph-in-loop.md) · [ADR-0017](0017-live-red-graph-viewer.md)
- Process: [DECISION_PROCESS.md](../DECISION_PROCESS.md) · Log: [DECISIONS.md](../DECISIONS.md)
