---
id: ADR-0009
title: "What counts as ground truth for 'found' and 'fixed'"
status: proposed
date: "2026-11-20"
deciders: [Dani, Ibrahim]
area: [eval, red, blue]
prs: [48]
issues: [35, 37, 38, 57]
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0009 — What counts as ground truth for "found" and "fixed"

## What PR #48 adds here

`src/ares/eval/juiceshop.py` turns Juice Shop's `/api/Challenges` JSON into
`Challenge(id, name, category, solved)` records. It accepts both the wrapped
(`{"status": ..., "data": [...]}`) and bare-list shapes and ignores unknown
fields. `challenges_url()` builds the URL only after the scope check passes. It
makes **no network call yet**; the fetch was meant to use the guarded HTTP
client (PR #49). 7 tests.

## Decision point

The eval number ("found X/Y, fixed X/Y without regression") needs an oracle the
agent can't fool. Which oracle(s)?

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Juice Shop `/api/Challenges`** (PR #48) | A challenge flips to `solved` when the app sees the exploit | Independent of our code; machine-readable | Juice Shop only; flips only on the exact action Juice Shop expects (e.g. the SSRF challenge needs a specific hidden URL, so a valid out-of-band proof wouldn't flip it); can't measure "fixed" (a patch doesn't un-solve it) |
| **B. Our replay oracle** (#57) | Replay the structured PoC; check the side-effect assertion | Any target; measures found **and** fixed; deterministic | We wrote it ("graded our own homework") — must itself be validated |
| **C. Labs' `poc.sh` oracles** | Exit code + `CONFIRMED` / `FIX VERIFIED` markers | Already exist for 12 labs; independent of Red's code | Labs only; bash |
| **D. B as primary, A and C as independent cross-checks** | Report agreement between oracles | Defensible to the grader; catches oracle bugs | More moving parts |

## Evaluation criteria

1. Can the agent fool it?
2. Measures both "found" and "fixed".
3. Independent of the code being evaluated.

## Benchmark needed?

Yes, a cheap one once #57 exists: an **oracle-agreement check**, running B and C
on all labs (vulnerable and fixed variants) and reporting how often they agree.

## Current lean (not a decision)

D.

## Decision

_Not decided._

## Notes on PR #48 itself

- Its README says the relevant categories are "SSRF and Broken Access Control";
  in v19.2.1 the SSRF challenge is *in* Broken Access Control. Doc fix only.

## Links

- Components: [Eval harness](../components/eval-harness.md), [Juice Shop target](../components/juice-shop-target.md), [OWASP labs](../components/owasp-labs.md), [Findings schema](../components/findings-schema.md)
- Related decisions: [ADR-0007 target](0007-v1-practice-target.md)
- Evaluation plan: [EVALUATION.md](../EVALUATION.md)
- PR: https://github.com/DaniSalman/ARES/pull/48 · Issues: #35, #57
