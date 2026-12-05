# Tasks

## 1. Pinned target

- [x] 1.1 Add `targets/juice-shop/docker-compose.yml` with a pinned, overridable image tag, port 3000, no volumes (reset-on-start), and a healthcheck; verify `docker compose config` parses the file
- [x] 1.2 Add `targets/juice-shop/README.md` with run/verify steps and the verify-and-bump note for the tag; verify the documented `docker compose up` command matches the file

## 2. Ground-truth parser

- [x] 2.1 Add `Challenge` dataclass and `parse_challenges` in `src/ares/eval/juiceshop.py`; verify unit tests parse both the wrapped (`data`) and bare-list shapes into typed records with correct solved state
- [x] 2.2 Add `challenges_url(base_url, guard)` that scope-checks the base first; verify a test shows an in-scope base returns the URL and an out-of-scope base raises `ScopeError`
- [x] 2.3 Run `ruff check .` and `pytest` and verify both are green

## Workflow follow-up

- Open a PR linking the backlog tasks with `Closes #N` once the backlog is seeded.
- Archive the change (`/opsx:archive`) after review and merge.
