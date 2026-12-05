# Tasks

## 1. Guarded HTTP client

- [x] 1.1 Add `GuardedTransport(httpx.BaseTransport)` in `src/ares/tooling/http.py` that scope-checks `request.url` before delegating to an inner transport; verify a unit test shows an in-scope request reaches the inner transport
- [x] 1.2 Add `guarded_client(guard, inner, **kwargs)` returning an `httpx.Client` on that transport; verify a test builds a client and makes an in-scope request against a mock inner transport
- [x] 1.3 Ensure `close()` delegates to the inner transport; verify the client closes cleanly

## 2. Scope-blocking tests

- [x] 2.1 Verify an out-of-scope request raises `ScopeError` and the inner (sentinel) transport is never called
- [x] 2.2 Verify a redirect to an out-of-scope host is blocked (mock returns 302 to an off-allowlist Location; follow-up raises `ScopeError`)
- [x] 2.3 Run `ruff check .` and `pytest` and verify both are green

## Workflow follow-up

- Open a PR linking the backlog task with `Closes #9` once the backlog is seeded.
- Archive the change (`/opsx:archive`) after review and merge.
