---
id: ADR-0013
title: "What to inherit from CAI now that it is out as a dependency"
status: accepted
date: "2026-11-22"
deciders: [Dani]
area: [red, tooling]
prs: []
issues: [59, 60]
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0013 — What to inherit from CAI

## Decision point

[ADR-0001](0001-red-agent-foundation.md) removed `cai-framework` as a *dependency*
(archived + an unpatched critical CVE), and [reference/cai.md](../reference/cai.md)
keeps CAI as "cited prior art." But CAI is still the richest worked example of an
offensive agent in this space — RvB, our anchor paper, built its Red team on it —
and throwing that design knowledge away to clean-room everything would be wasteful.
So, separately from the dependency question: **what do we deliberately take from
CAI, and in what form, without inheriting its code, its license, or its CVE?**
This matters now because the prompt/persona design (#59) and the Red tool set (#60)
are about to be designed, and CAI is the best reference for both.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Ignore CAI** | clean-room our own personas and tool set from scratch, no reference | no license/provenance questions at all | throws away a proven, worked design; slower; re-derives what already works; weakens the "we studied the field" story |
| **B. Inherit CAI's *ideas* as cited reference** *(chosen)* | read CAI's personas (`src/cai/prompts/*.md`), its tool roster (the ATT&CK-style `src/cai/tools/*` taxonomy) and how the tools relate; **re-implement in our own words/code**, cite CAI (arXiv:2504.06017) as prior art | leverages a proven design; license-safe (ideas, not text/code); CVE-safe (no tools imported); *strengthens* the writeup ("what the field used, what we kept, what we changed") | requires discipline not to copy proprietary text verbatim; the mapping to our schema is our own work |
| **C. Vendor CAI's code** | lift selected modules (e.g. the `agents/` loop, specific tools) into our tree | maximal reuse of actual code | the valuable parts (`tools/`, `prompts/`) are **proprietary, research-use-only**; the only MIT part (`agents/`) is a stale fork of `openai-agents-python`; archived upstream; the CVE lives in `tools/`. Indefensible provenance for an anti-hype grader |

## Evaluation criteria

In priority order:
1. **Clean provenance / license** — nothing research-use-only or archived enters the repo.
2. **No inherited vulnerability** — none of CAI's tool code (where the CVE lives).
3. **Defensible to the grader** — a clear, honest "studied the field, took the ideas, built our own" narrative.
4. **Leverage** — reuse as much *proven design* as possible; don't re-derive what works.
5. **Effort** — reference is cheap; reimplementation is the work we were doing anyway.

## Evidence

Verified against CAI's own repo (2026-11-22, see [reference/cai.md](../reference/cai.md)):

- **The valuable layers are license-locked.** `src/cai/tools/*` and
  `src/cai/prompts/*.md` are covered by CAI's **proprietary "research purposes
  only"** licence ("commercial, professional, or production use … strictly
  prohibited"). Only `src/cai/agents/` is MIT — and it is a **fork of
  `openai/openai-agents-python`**, so the loop worth having is better taken from
  that maintained upstream than from CAI (see the SDK evaluation, #59/#60).
- **The CVE is in the tool layer** (GHSA-jfpc-wj3m-qw2m, command injection), which
  Option B never imports. ARES has its own `GuardedRunner`.
- **The ideas are not license-locked.** A tool taxonomy and a persona's *approach*
  are not copyrightable; re-expressing them in our own prompts and code is clean.
- **CAI is rich reference material:** ~35 persona prompts (`system_red_team_agent.md`,
  `system_bug_bounter.md`, …) and an ATT&CK-structured tool roster
  (reconnaissance, exploitation, privilege-escalation, lateral-movement, web, …).

## Benchmark needed?

**No.** The options differ on licence, provenance and effort — not on anything
measurable, and the choice is cheap to reverse. Per
[DECISION_PROCESS.md](../DECISION_PROCESS.md), record the reasoning. (The separate
*loop-substrate* question — hand-rolled vs the OpenAI Agents SDK — may get a spike;
that is #59/#60, not this ADR.)

## Decision

**Option B — inherit CAI's ideas as cited reference, not its code.** Accepted by
Dani, 2026-11-22.

Concretely, CAI is a **design input** we deliberately build on:

- **Personas:** CAI's red-team / bug-bounty persona prompts inform how we write the
  Red agent's own system prompt and (later) any sub-agent personas. We read them,
  take the *approach*, and author our own text — we do **not** copy the proprietary
  prompt text verbatim.
- **Tool roster & relationships:** CAI's tool taxonomy — *which* tools a capable
  offensive agent is given, grouped by phase (recon → exploitation → priv-esc →
  lateral movement → …), and how they feed one another — is the reference for
  designing ARES's own container tool set (#60) as it grows past the skeleton's two
  actions.
- **Attribution:** CAI (arXiv:2504.06017) is cited as prior art wherever its design
  shaped ours — which is a strength in the writeup, not a liability.

Dani's reasoning: building on ideas that are already there and known to work is
high-value; the only things that made CAI unusable were the *code*, the *licence*
and the *CVE*, none of which attach to the ideas.

## Consequences

- **No CAI code enters the repo**, and `cai-framework` stays off the install
  requirements (reaffirms [ADR-0001](0001-red-agent-foundation.md)).
- The **Red tool-set decision (#60)** and **prompt/model decision (#59)** explicitly
  draw on CAI as a reference input, with attribution.
- A **licence boundary** we must hold: take the *idea*, write our own words. Nothing
  research-use-only is copied verbatim into the repo.
- Keeps CAI's role coherent: **out as a dependency (ADR-0001), in as cited prior art
  and a design reference (this ADR).**
- **Revisit if:** CAI is un-archived and cleanly re-licensed (unlikely), which would
  reopen only the dependency question, not this one.

## Links

- Related decisions: [ADR-0001 foundation](0001-red-agent-foundation.md) (CAI out as a dependency)
- Reference / landscape: [CAI](../reference/cai.md) · [Strix](../reference/strix.md)
- Issues: Red tool set (#60), prompt + model (#59)
