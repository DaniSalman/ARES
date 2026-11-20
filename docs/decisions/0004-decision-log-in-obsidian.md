---
id: ADR-0004
title: "Where and how design decisions are recorded"
status: proposed
date: "2026-11-20"
deciders: [Dani]
area: [infra]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0004 — Where and how design decisions are recorded

## Decision point

We want every design decision, its alternatives, the evidence (including
benchmarks) and what it is linked to, browsable as a graph in Obsidian. Where
does that vault live, and what link format does it use? The draft built on local
branch `infra/chore/decision-vault` uses option A, but that is a starting point to
evaluate, not a decision.

## Options

| Option | How it works | Pros | Cons |
|---|---|---|---|
| **A. Vault = `docs/` in the ARES repo** | Open `docs/` as the vault; `.obsidian/` config committed, per-user state ignored | Versioned with the code; a PR can change code and its decision record together; teammates and their agents read the same records; existing ADRs and architecture docs become graph nodes; renders on GitHub | `.obsidian/` folder in the repo; half-finished notes are visible to the team; links to `src/` can't resolve (outside the vault), so code is referenced by path |
| **B. Vault = repo root** | Open the whole repo, exclude noisy folders | Links to code files, `AGENTS.md`, `README.md` resolve | `labs/`, `exercises/`, `openspec/` and `.venv/` add hundreds of unrelated notes; exclusion list to maintain |
| **C. Private vault outside the repo** | A personal folder on your machine | Free-form; nothing is shared until you choose | Teammates and their agents can't see decisions; drifts from the code; PRs can't link to it |
| **D. No Obsidian** | Keep ADRs + GitHub issues only | No new tooling | No graph, which is the point of the request |

**Sub-decision: link style.** Relative Markdown links (draft) render on GitHub
and still show in Obsidian's graph; `[[wikilinks]]` are nicer to type but break on
GitHub.

## Evaluation criteria

1. Teammates and agents can read and follow it.
2. Stays in sync with the code.
3. The graph is useful (signal, not noise).
4. Low maintenance.

## Evidence

- Obsidian 1.13.7 is installed on Dani's machine (winget reports 1.15.1 available).
- The repo already has `docs/decisions/` with ADRs 0001–0003 in plain Markdown.

## Benchmark needed?

No. This is a workflow choice and cheap to reverse (it's a folder of Markdown).
Try option A for a week, then decide.

## Decision

_Not decided._

## Consequences

If A is accepted: `CLAUDE.md`, `AGENTS.md` and the PR template point to the
process, so every PR links its decision record.

## Links

- Process: [DECISION_PROCESS.md](../DECISION_PROCESS.md)
- Log: [DECISIONS.md](../DECISIONS.md)
- Related decisions: [ADR-0002 GitHub, not Jira](0002-github-not-jira.md)
