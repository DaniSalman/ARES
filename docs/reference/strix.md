---
kind: reference
title: "Strix — the closest existing thing to ARES's Red half"
updated: "2026-11-20"
verified: "2026-11-20 (GitHub API + README)"
sources:
  - https://github.com/usestrix/strix
  - https://raw.githubusercontent.com/usestrix/strix/main/README.md
  - https://strix.ai
---

# Strix

> Reference / landscape note. Not a decision. Captures what Strix is and how to
> position it against ARES, for the foundation decision
> ([ADR-0001](../decisions/0001-red-agent-foundation.md)), the baseline benchmark
> ([BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)), and the poster.

## What it is

An **open-source AI penetration-testing tool** — a company product (strix.ai,
with a paid cloud tier) whose free CLI is on GitHub. Its own promise:

> "Autonomous AI penetration testing agents that act just like real hackers —
> they run your code dynamically, find vulnerabilities, and validate them through
> actual proofs-of-concept."

Verified 2026-11-20 (GitHub API): Apache-2.0, Python, created 2025-08-05, last
push 2026-11-19, ~77k stars, ~618 open issues, not archived.

## What it offers (from its README)

- Runs the agent + tools inside a **Docker sandbox** (auto-pulls a sandbox image).
- Agent capabilities: **HTTP intercepting proxy** (Caido), **automated browser**
  (XSS/CSRF/auth flows), **interactive shell/terminal**, a **Python sandbox for
  PoC exploits**, **recon/OSINT**, and **SAST + DAST**.
- Target classes — exactly ARES's: **IDOR, SSRF**, SQLi, XSS, auth bypass,
  business logic, API bugs. Claims **real PoC validation** ("working PoCs, not
  false positives").
- Usage: a **CLI** — `strix --target https://your-app.com` or `--target ./code`.
  Needs your own LLM API key; hosted or local (Ollama) models via LiteLLM under
  the hood. Results to `strix_runs/<name>`, a local viewer, headless/CI mode.

## Why it is NOT ARES's foundation

(Reasons feeding [ADR-0001](../decisions/0001-red-agent-foundation.md).)

- **End-user CLI, not a library.** No documented Python API, agent loop, or
  stable trajectory/finding schema for the open-source tool. ARES is graded on an
  inspectable trajectory and a custom Red→Blue PoC contract; wrapping a black box
  fights that.
- **Scope is policy, not structural.** README says "authorized use only … stay
  within scope" — a warning, not an enforced allowlist, and the sandbox's network
  isolation is undocumented. ARES's rule #1 is structural.
- **It does Blue too** ("find *and* fix"), which muddies a Red/Blue split where
  Ibrahim owns Blue.
- **Moving commercial target** (paid cloud, pushes you toward it).

## Strix vs ARES — positioning

| Dimension | Strix | ARES |
|---|---|---|
| What it is | Funded product (OSS CLI + paid cloud), optimized to *find bugs* | 3-person course project: a *studied* Red→Blue hardening loop |
| Core contribution | Attack + validate (and auto-fix) | **Close the loop:** attacker drives defender, patch, **re-test to prove the fix** (RvB's idea) |
| What's valued | Does it find real bugs? | Inspectable **trajectory**, **structural** scope, defensible **eval**, the decision log |
| Transparency | Closed CLI; loop/trace/schema not exposed | Own loop, schema, confirmation rule, JSONL trace |
| Scope enforcement | Policy ("stay in scope") | Structural (allowlist + container isolation) |
| Red/Blue | One tool does both | Two agents; the split is the point |

**The gap Strix does not fill:** the adversarial hardening loop — Red forcing Blue
to produce a *real* fix (not a service-breaking one), measured with TDSR/FDSR/SDR.
That is [RvB](../EVALUATION.md)'s contribution and ARES's, not Strix's. Strix
attacks; ARES studies *attack → patch → proven fix*.

## How ARES uses Strix

1. **Proof the design is sound** — a serious team independently built ARES's
   chosen architecture (agent + tools in a Docker sandbox, PoC-validated;
   see [ADR-0005](../decisions/0005-tool-execution-model.md)). De-risks the choice.
2. **Baseline / yardstick** — run Strix on the same Juice Shop / lab targets, with
   the **same model pinned**, and compare find-only (Strix) against ARES's
   find + patch + prove. Feeds [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)
   and the eval baseline ([ADR-0009](../decisions/0009-ground-truth-source.md)).
   *Caveat:* Strix needs its own API key + budget; a fair comparison pins the model.
3. **Reference** for what a mature tool gives its agent (proxy, browser, shell,
   PoC runtime) — informs ARES's own container tool set (#60).

## Links

- Decisions: [ADR-0001 foundation](../decisions/0001-red-agent-foundation.md) · [ADR-0005 shell-in-container](../decisions/0005-tool-execution-model.md)
- Benchmark: [BENCH-001](../benchmarks/BENCH-001-red-foundation-a-vs-b.md)
- Related reference: [CAI](cai.md)
- Components: [Red engine](../components/red-engine.md)
