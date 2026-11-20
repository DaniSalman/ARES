<!-- ARES pull request. See AGENTS.md §5. -->

## What & why

<!-- One or two sentences. What does this change do? -->

Closes #<!-- issue number — REQUIRED. Every PR closes an issue. -->

## OpenSpec change

<!-- Name the change under openspec/changes/ this implements, or "n/a (trivial)". -->

## Decision record(s)

<!-- Link each docs/decisions/NNNN-*.md this PR depends on, with its status.
     If any is not `accepted`, open this PR as a draft. See docs/DECISION_PROCESS.md. -->

## Checklist

- [ ] Linked to its issue above with `Closes #N`.
- [ ] Every design choice in this PR has an **accepted** decision record linked above.
- [ ] Implements a reviewed OpenSpec change (or is trivial per AGENTS.md §2).
- [ ] **Scope:** no new out-of-scope host access; the allowlist guard is intact.
- [ ] **Confirmation:** any "confirmed" finding is backed by an executed PoC with an observable side effect.
- [ ] Tests and/or the eval harness updated; `ruff`, `pytest`, and `openspec validate --all` pass locally.
- [ ] No secrets, real traces, or target data committed.

## Notes for reviewers

<!-- Anything specific to look at. For security-relevant changes, call out the
     scope/confirmation implications explicitly. -->
