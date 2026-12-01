---
id: ADR-0007
title: "Which practice target(s) v1 runs against"
status: proposed
date: "2026-11-20"
deciders: [Dani, Ibrahim]
area: [infra, red, blue, eval]
prs: [48, 56]
issues: [32, 33, 34, 51, 52, 53]
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0007 — Which practice target(s) v1 runs against

## Decision point

PR #48 adds OWASP Juice Shop as the v1 target. Since then Ibrahim merged 12 small
OWASP labs (PR #56), each with a vulnerable app, a fixed app and a `poc.sh`. The
Red agent, the Blue agent and the eval harness all need a target, and they need
different things from it: Red needs realism, Blue needs to **patch and rebuild**
it quickly, eval needs ground truth. Which target(s) do we commit to?

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Juice Shop only** (PR #48) | Pinned Docker image on `127.0.0.1:3000` | Realistic full app; ~100 challenges; machine-readable ground truth (`/api/Challenges`); DB resets on restart; well known to the grader | Blue must patch its **source** and rebuild the image to re-test, which is slow (to be measured); its SSRF challenge is difficulty 6 of 6, so the agent may never solve it |
| **B. OWASP labs only** (PR #56) | Each lab is a small Node app on `127.0.0.1:40NN` | Tiny and fast; vulnerable + fixed + `poc.sh` oracle for every lab, so Blue's patch-and-re-test loop is cheap; 12 vuln classes incl. IDOR (001, 012) and SSRF (008) | Mostly self-built ("graded our own homework" critique); little to discover in recon |
| **C. DVWA or WebGoat** | Classic training apps | Familiar | DVWA has no native SSRF; WebGoat is harder to score programmatically (per the 2026-10-26 research review) |
| **D. ClassMate staging** | Our own real app | Strongest "real problem" story | No ground truth; must never touch production; needs an RoE entry |
| **E. Labs for development + Blue loop, Juice Shop for the realistic eval/demo slice** | Combine A and B | Each target does what it's good at; labs unblock Red and Blue now | Two targets to maintain; results must be reported per target |

## Evaluation criteria

1. Blue can patch and re-test it in a reasonable cycle time.
2. Ground truth exists that isn't our own code.
3. Realism the grader will accept.
4. Start-up and run time (eval needs many runs).

## Evidence

- Juice Shop v19.2.1 `data/static/challenges.yml`: **View Basket** (`basketAccessChallenge`) is difficulty 2; **SSRF** (`ssrfChallenge`) is difficulty 6, category *Broken Access Control*.
- Labs manifest: `labs/owasp/manifest.yaml` (Ibrahim), oracle = `poc.sh` exit code + `CONFIRMED` / `FIX VERIFIED` markers.

## Benchmark needed?

A small one would settle criterion 1 and 4: time-to-ready and time to apply a
patch and re-test, Juice Shop vs a lab. It needs the Juice Shop image pulled
(not done yet; needs your OK to download).

## Current lean (not a decision)

E.

## Decision

_Not decided._

## Consequences

If E: the eval report states results per target, and the Red agent is developed
against labs 001 → 012 → Juice Shop.

## Links

- Components: [Juice Shop target](../components/juice-shop-target.md), [OWASP labs](../components/owasp-labs.md), [Blue agent](../components/blue-agent.md), [Eval harness](../components/eval-harness.md)
- Related decisions: [ADR-0008 Juice Shop config](0008-juice-shop-pin-and-runtime-config.md), [ADR-0009 ground truth](0009-ground-truth-source.md)
- PRs: https://github.com/DaniSalman/ARES/pull/48 · https://github.com/DaniSalman/ARES/pull/56
