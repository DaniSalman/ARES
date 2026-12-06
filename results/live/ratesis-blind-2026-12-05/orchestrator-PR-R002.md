# Orchestrator-authored draft PR (live blind run)

The ARES orchestrator decided to publish and wrote this PR body itself for finding R-002,
then opened it as a DRAFT on the private demo repo. GitHub Actions CI (backend-tests) ran
on the PR and passed. Shown here as evidence; the repo is private.

- PR: #2 (DRAFT, open), head branch main-ARES-1796498793
- CI: backend-tests — pass

---

## Summary

This draft PR addresses finding **R-002**, surfaced by Red during the review-first adversarial loop.

## Background

- **Red** identified the vulnerability described in R-002.
- **Blue** produced a candidate fix.
- I reviewed Blue's diff and judged it a valid remediation for the reported issue.
- **Red** re-attacked the patched code; that re-attack was selected, meaning the fix held up against the follow-up attempt per the review process.

## Status and honesty note

This change is **review-selected**: it is credible based on my review of the diff and the selected re-attack, but it has **not** been independently verified. I have not run the functional tests — GitHub Actions CI will run them once this PR is open. Please treat the CI results and any further review as the source of truth before considering merge.

## What to check

- CI functional test results on this branch.
- That the diff matches the intended scope of the R-002 remediation and introduces no unrelated changes.
- Any residual edge cases Red's re-attack did not cover.

## Caveat

No claims of confirmation, verification, or testing are made here. This is a draft for review.

---
> **Review-first selection — NOT independently verified.** Review-accepted and selected as the working source after a Red re-attack; functional validation is GitHub Actions CI on this PR, not a local ARES check. A draft for human review and merge — not an approved, tested or merged result.

- Base: `main` @ `960385891089`
- Head: `main-ARES-1796498793` @ `04710e588fca`

🤖 Generated with [Claude Code](https://claude.com/claude-code)

## Verifiable facts (captured 2026-12-05)

The demo repo is **private** (it holds the seeded-vulnerability app), so the PR link is
not publicly viewable — this file is the self-contained record of the PR the orchestrator
opened.

- PR **#2**, **OPEN (draft)**, base `main`, head `main-ARES-1796498793` @ `d980aec216fc`.
- Title: *ARES review-first repair: R-002..R-005 (JWT alg=none, IDOR, SQLi, account enumeration)*.
- Opened and authored by the ARES orchestrator (body above is its own text).
- Files changed by the cumulative fix (names only; the app source is not reproduced here):
  - `backend/.../service/AuthService.java`
  - `backend/.../service/CourseService.java`
  - `backend/.../service/MailService.java`
  - `backend/.../service/OtpService.java`
  - `backend/.../service/ProfessorService.java`
  - `backend/.../util/config/TokenService.java`
- **GitHub Actions CI (`backend-tests`) ran on this PR and passed** (two runs).
- Status is review-selected, not independently verified — CI and human review are the gate.
