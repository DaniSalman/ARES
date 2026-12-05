---
id: ADR-0004
title: "Where the decision vault lives"
status: accepted
date: "2026-11-20"
deciders: [Dani]
area: [infra]
prs: []
issues: []
benchmarks: []
supersedes:
superseded_by:
---

# ADR-0004 — Where the decision vault lives

## Decision point

We keep every design decision, its alternatives, the evidence (including
benchmarks) and what it links to, browsable as a graph in Obsidian. The vault is
**for the team and the grader**: a neat, easy way to showcase our design
decisions. Where does it live?

This was settled in two steps: first *in the repo or not*, then *which folder is
the vault*.

## Step 1 — in the repo, or somewhere else?

| Option | Pros | Cons | Outcome |
|---|---|---|---|
| **In the ARES repo** | Versioned with the code; a PR can carry code + spec + decision; teammates, their agents and the grader see it; renders on GitHub | Tied to git branches; drafts visible to the team; changes go through PRs | **Chosen** (team + grader audience) |
| Separate decisions repo | Edit freely; unaffected by code branches | Second repo; can't land with the code; agents don't see it | Rejected |
| Private folder (no git) | Fastest, private | Team and grader never see it | Rejected |
| Hybrid: private drafts + copies in the repo | Private thinking, shared record | Two places; copies drift | Rejected |
| No Obsidian (ADRs + issues only) | No tooling | No graph | Rejected |

## Step 2 — which folder is the vault?

The decision notes stay in `docs/decisions/`, `docs/components/` and
`docs/benchmarks/` whichever folder is the vault root. The root only changes
what Obsidian shows next to them and where its `.obsidian/` settings sit, so this
is cheap to reverse (move one folder).

Measured on 2026-11-20 (Obsidian skips dot-folders such as `.git`, `.venv`,
`.github`, `.claude`):

| Folder | Markdown notes | Relevant? |
|---|---|---|
| `docs/` | 33 | Yes |
| repo root files | 5 (`README`, `AGENTS`, `CLAUDE`, `CONTRIBUTING`, project context) | Yes |
| `openspec/` | 4 on `main`; +15 once PRs #47–49 merge | Yes: the specs decisions link to |
| `labs/` | 13 | Mostly: labs are a component |
| `exercises/` | 25 | Probably not |
| `src/`, `tests/` | 0 notes, 25 code files | Code can show as graph nodes |

> **Correction.** An earlier draft of this record claimed the repo-root option
> would add "hundreds of unrelated notes". That was not measured; the real
> figure is 25 exercise notes, plus package READMEs inside `node_modules` if labs
> 009/011 are run. Both are now excluded in the vault settings.

| Option | Decision ↔ OpenSpec link in graph | Decision ↔ code link in graph | Unrelated notes | Files to move | Work per additional PR |
|---|---|---|---|---|---|
| **A. `docs/` is the vault** | No (GitHub only) | No | None | None | One decision `.md` + one log row |
| **B. Repo root is the vault** | **Yes** | **Yes** (with "detect all file extensions") | Excluded by settings | None | One decision `.md` + one log row |
| **C. New `vault/` folder** | No | No | None | Move ADRs 0001–0003, fix links | One decision `.md` + one log row |

## Evaluation criteria (Dani's)

1. Least work on each additional PR.
2. Design choices registered cleanly.
3. Easiest integration with Obsidian.

## Decision

**B: the repository root is the Obsidian vault.** Decided by Dani on
2026-11-20. Dani gave the three criteria above and asked the agent to pick
whichever option best meets them.

Why B: per-PR work is the same for all three options (one decision file plus one
row in [DECISIONS.md](../DECISIONS.md)), and decisions are stored in the same
place. B is the only option where a decision record links to its OpenSpec change
and to the code it affects *inside* the graph. That is exactly what Dani's
"decision record rides with the OpenSpec spec" flow needs. Its one-time cost is
a short exclusion list in `.obsidian/app.json`. C costs file moves for no gain
over A.

Link style (sub-decision, kept from the first draft): ordinary relative
Markdown links, so notes render on GitHub as well as in Obsidian.

## Consequences

- `.obsidian/` (shared settings) is committed at the repo root; per-user
  workspace files are git-ignored.
- Obsidian shows whichever branch is checked out; to see the merged log, have
  `main` checked out.
- **Not yet verified:** the vault has not been opened in Obsidian yet, so the
  graph settings and the links to code files are untested.

## Still open (separate decisions, not settled here)

How a decision record gets added on each PR: Dani's proposal is that the
teammate writing the OpenSpec spec for a decision made in an agent chat also adds
the decision `.md`, so it reaches the vault when merged to `main`. Four
refinements were raised and are undecided:

1. Draft the full record during the agent chat, not afterwards.
2. Which file holds the reasoning: the decision record or OpenSpec's `design.md`.
3. What to do for decisions that have no OpenSpec change.
4. Whether proposed and rejected decisions also land on `main`.

## Links

- Process: [DECISION_PROCESS.md](../DECISION_PROCESS.md)
- Log: [DECISIONS.md](../DECISIONS.md)
- Vault settings: `.obsidian/app.json` at the repo root (not linked: Obsidian hides dot-folders)
- Related decisions: [ADR-0002 GitHub, not Jira](0002-github-not-jira.md)
