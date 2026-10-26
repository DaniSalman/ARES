# Project Management — how ARES runs on GitHub

**Decision: everything lives on GitHub — one repo + one org-level GitHub Project.
No Jira.** Full rationale in
[`decisions/0002-github-not-jira.md`](decisions/0002-github-not-jira.md). The
short version: native PR↔issue linking (`Closes #N` auto-closes and cross-links)
is the single thing we care about most, an agent that writes code reads GitHub
directly, and a second tool is pure overhead for a 3-person team.

## 1. The hierarchy

We model **Epic → Story → Task/Bug** with GitHub **issue types** + **sub-issues**:

- **Epic** (`type:epic`) — a large capability.
- **Story** (`type:story`) — a user-visible slice under an epic.
- **Task** (`type:task`) / **Bug** (`type:bug`) — one PR each.

Sub-issues nest tasks under stories and stories under epics, so the Project board
renders the tree. Sub-issues, issue types, and issue dependencies are all
GA on GitHub and manageable from the GitHub CLI (`gh` 2.94.0+).

## 2. The Project board fields

Create these custom fields on the org Project:

| Field | Values |
|-------|--------|
| `Status` | Backlog / Ready / In progress / In review / Done |
| `Priority` | P0 / P1 / P2 / P3 |
| `Size` | XS / S / M / L |
| `Area` | red / blue / scope / tooling / eval / infra |
| `Iteration` | Iter 0 / Iter 1 / Iter 2 / Iter 3 / Iter 4 / v2-stretch |

Views: a **Board** by Status, a **Table** grouped by Epic, and a **Roadmap** by
Iteration.

## 3. What is automated vs. manual

**Automated (in-repo, runs on the built-in `GITHUB_TOKEN`):**
- Labels — [`.github/labels.yml`](../.github/labels.yml) applied by
  `sync-labels.yml`.
- Milestones + the full epic/story/task backlog — [`backlog/backlog.yml`](../backlog/backlog.yml)
  created by `seed-backlog.yml` (manual `workflow_dispatch`, idempotent by title),
  including sub-issue links via GraphQL.

**Manual, one-time, by a maintainer (needs scopes `GITHUB_TOKEN` lacks):**
These require a Personal Access Token (classic) with `project` + `repo` scope, or
doing it in the UI:
1. **Create the org Project** and add the custom fields in §2.
2. **Define org issue types** (`Epic`, `Story`, `Task`, `Bug`) in org settings →
   Planning → Issue types (issue *types* are an org-level concept; the seed
   workflow falls back to `type:*` labels if types aren't defined yet).
3. **Add the repo to the Project** and set the Project's auto-add workflow so new
   issues land on the board.
4. **Branch protection on `main`:** require a PR, one approving review, and
   passing CI (`ci` + `openspec-validate`) before merge. This is the mechanism
   that "forces the whole team to use" the contract.

A step-by-step for the manual part is in
[`decisions/0003-one-time-github-setup.md`](decisions/0003-one-time-github-setup.md).

## 4. Day-to-day flow

1. Pick a `Ready` task on the board (or file one with the template).
2. Non-trivial? Write an OpenSpec proposal, get it reviewed.
3. Branch, implement, `Closes #N` in the PR, pass CI, get a review, squash-merge.
4. The issue auto-closes; the board moves the card to Done.

## 5. Running the backlog seed

Once the repo is on GitHub and (optionally) issue types exist:

```bash
# via the GitHub UI: Actions → "Seed backlog" → Run workflow
# or locally with the GitHub CLI authenticated as a maintainer:
python backlog/seed_backlog.py --repo DaniSalman/ARES --backlog backlog/backlog.yml
```

The script and workflow are idempotent — re-running won't duplicate issues that
already exist by title.
