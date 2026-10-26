<!-- ARES pull request. See AGENTS.md §5. -->

## What & why

<!-- One or two sentences. What does this change do? -->

Closes #<!-- issue number — REQUIRED. Every PR closes an issue. -->

## OpenSpec change

<!-- Name the change under openspec/changes/ this implements, or "n/a (trivial)". -->

## Checklist

- [ ] Linked to its issue above with `Closes #N`.
- [ ] Implements a reviewed OpenSpec change (or is trivial per AGENTS.md §2).
- [ ] **Scope:** no new out-of-scope host access; the allowlist guard is intact.
- [ ] **Confirmation:** any "confirmed" finding is backed by an executed PoC with an observable side effect.
- [ ] Tests and/or the eval harness updated; `ruff`, `pytest`, and `openspec validate --all` pass locally.
- [ ] No secrets, real traces, or target data committed.

## Notes for reviewers

<!-- Anything specific to look at. For security-relevant changes, call out the
     scope/confirmation implications explicitly. -->
