# ADR 0003 — One-time GitHub setup (maintainer runbook)

- **Status:** ACCEPTED (runbook)
- **Date:** 2026-10-26

Most of the GitHub setup is automated from the repo (labels, milestones, the
backlog of issues — see [`../PROJECT_MANAGEMENT.md`](../PROJECT_MANAGEMENT.md)).
A few steps need a human maintainer because they require org-level scopes that
the automatic `GITHUB_TOKEN` does not have. Do these once, in order.

## 0. Prerequisites

- You are a maintainer with admin rights on the GitHub repo/org. All three team
  members are equal co-owners and co-maintainers; the repo currently lives under
  the `DaniSalman` GitHub account, so any one of the three can do this once admin
  access is shared.
- Install GitHub CLI and authenticate:
  ```bash
  gh auth login                 # or: gh auth login --scopes 'repo,project,read:org'
  gh auth status
  ```
  (Windows: `winget install --id GitHub.cli`.)

## 1. Push the repo (forces the contract onto `main`)

The initial commit — `AGENTS.md`, OpenSpec, CI, templates — should already be on
`main`. If not:
```bash
git push -u origin main
```

## 2. Turn on branch protection (the "forcing function")

This is what makes the whole team actually use the process: no direct pushes to
`main`, PR + review + green CI required.
```bash
gh api -X PUT repos/DaniSalman/ARES/branches/main/protection \
  -H "Accept: application/vnd.github+json" \
  -f "required_status_checks[strict]=true" \
  -f "required_status_checks[contexts][]=ci" \
  -f "required_status_checks[contexts][]=openspec-validate" \
  -F "enforce_admins=true" \
  -F "required_pull_request_reviews[required_approving_review_count]=1" \
  -F "restrictions="
```

## 3. Define org issue types (optional but recommended)

Org settings → Planning → **Issue types**: add `Epic`, `Story`, `Task`, `Bug`.
If you skip this, the backlog seeder falls back to the `type:*` labels (already
defined in [`../../.github/labels.yml`](../../.github/labels.yml)), so nothing
breaks.

## 4. Create the org Project and its fields

```bash
# create (owner = your org login, or your user for a user-level project)
gh project create --owner DaniSalman --title "ARES"
```
Then in the Project UI add the custom fields from `PROJECT_MANAGEMENT.md` §2
(`Status`, `Priority`, `Size`, `Area`, `Iteration`) and create Board / Table /
Roadmap views. Enable the Project's **auto-add** workflow so new repo issues land
on the board.

## 5. Seed labels, milestones, and the backlog

Labels sync automatically on push to `main` (`sync-labels` workflow). For the
backlog:
```bash
# Actions → "Seed backlog" → Run workflow   (uses GITHUB_TOKEN)
# or locally:
python backlog/seed_backlog.py --repo DaniSalman/ARES --backlog backlog/backlog.yml
```
Idempotent — safe to re-run.

## 6. Invite the team

```bash
gh api -X PUT repos/DaniSalman/ARES/collaborators/<github-username> -f permission=push
```
Make sure all three team members (Ibrahim, Dani, Samer) are collaborators with
equal rights (and members of the org Project). Current handles: `lbrahimKhaled`,
`DaniSalman`, `samerrbarakat`.

## Done

The repo now enforces: PR-only `main`, required review + CI, labels and backlog
in place, board ready. Everything else (OpenSpec, scope rules) is enforced by CI
and `AGENTS.md`.
