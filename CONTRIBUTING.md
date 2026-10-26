# Contributing to ARES

Short version — the full contract is in [`AGENTS.md`](AGENTS.md). Read it first.

## Before you write code

1. Read [`AGENTS.md`](AGENTS.md) and
   [`docs/RULES_OF_ENGAGEMENT.md`](docs/RULES_OF_ENGAGEMENT.md).
2. Find or file an issue (use the templates). One task = one PR.
3. For anything non-trivial, write an **OpenSpec proposal** first
   (`/opsx:propose "<idea>"`) and get it reviewed.

## The loop

```bash
git switch -c red/task/<slug>          # branch off main
# ... implement against the approved spec ...
ruff check . && pytest && openspec validate --all
git commit -m "add <thing>"            # imperative mood
git push -u origin HEAD
# open a PR whose body says: Closes #<issue>
```

## PR checklist (the template enforces this)

- [ ] Linked to its issue with `Closes #N`.
- [ ] Names the OpenSpec change it implements (if any).
- [ ] Scope allowlist respected; no new out-of-scope host access.
- [ ] "Confirmed" findings are backed by an executed PoC.
- [ ] Tests / eval updated; CI green.
- [ ] One teammate review.

## Security of the project itself

- Never commit secrets. `.env` is git-ignored; use [`.env.example`](.env.example).
- Never commit real attack traces, findings, or target data (`runs/`, `traces/`,
  `findings/` are ignored).
- All external-tool execution must go through the scope-guarded runner in
  `src/ares/tooling/` — never call `subprocess` against a target directly.

## Code style

- Python ≥ 3.12, `ruff` for lint/format, `mypy` for types, `pytest` for tests.
- Keep functions small and name files/components clearly so issues can point at
  them (see the agent-legible filing rule in `AGENTS.md`).
