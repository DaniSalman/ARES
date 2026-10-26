# ADR 0002 — Project management on GitHub, not Jira

- **Status:** ACCEPTED
- **Date:** 2026-10-26
- **Deciders:** Dani, Ibrahim, Samer

## Context

We need epics → stories → tasks, PR↔issue linking, and a board, for a 3-person
course project where AI agents also contribute code.

## Decision

**One org, one repo, one org-level GitHub Project. No Jira, no second tracker.**

## Why

- **Native PR↔issue linking is the thing we care about most.** `Closes #N`
  auto-links and auto-closes on merge; the issue timeline shows the linked PR,
  commits, and reviews. A Jira↔GitHub connector cannot match native tightness,
  and splitting epics (Jira) from PRs (GitHub) breaks the exact link we want.
- **Agents read GitHub directly.** Issues, labels, PRs, reviews are one API the
  coding agent already operates in. Two systems = two sources of truth to
  reconcile = context loss.
- **GitHub already models the hierarchy.** Issue types + sub-issues + custom
  fields + board/table/roadmap views cover what we'd go to Jira for.
- **For 3 people, a second tool is overhead with no payoff.** Jira earns its keep
  at org scale with non-engineering stakeholders — not here.

## When we'd reconsider

Only if a non-engineering stakeholder needed reporting GitHub can't provide. Not
the case for this course.

## Consequences

See [`../PROJECT_MANAGEMENT.md`](../PROJECT_MANAGEMENT.md) for the board fields,
automation, and the one-time manual setup.
