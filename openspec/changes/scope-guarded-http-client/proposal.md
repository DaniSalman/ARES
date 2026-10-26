# Proposal

## Why

The Red agent and the eval harness need to make HTTP requests to the target
(recon, the `/api/Challenges` ground-truth fetch, SSRF probes). Every one of
those requests must be scope-checked — an SSRF test in particular could trick a
naive client into calling an internal or external host. We need one guarded HTTP
client so no agent code can reach a host off the allowlist, enforced before the
connection opens.

## What Changes

- Add `GuardedTransport`, an `httpx` transport that scope-checks each request's
  URL via the allowlist guard BEFORE delegating to the real transport — so an
  out-of-scope host raises `ScopeError` and no connection is made.
- Add `guarded_client(...)` returning a preconfigured `httpx.Client`.
- The check runs per request, so a redirect to a new host is re-checked (a
  redirect cannot escape the allowlist).
- Unblocks the live `/api/Challenges` fetch (which currently ships parse-only)
  and all target HTTP in the Red loop.

Out of scope (v1): the recon/probe wrappers that use the client (separate tasks),
async client support (add if needed), and any change to the allowlist itself.

Scope constraint: this *extends* structural enforcement
(docs/RULES_OF_ENGAGEMENT.md) to the HTTP layer. It adds no way to bypass the
allowlist; the guard is consulted at the transport layer, before egress.

## Capabilities

### New Capabilities
- `outbound-http`: how ARES makes outbound HTTP requests — every request passes
  the scope allowlist at the transport layer before any connection, including
  across redirects.

### Modified Capabilities
<!-- none -->

## Impact

- New: `src/ares/tooling/http.py`, `tests/test_http_guard.py`.
- Dependencies: `httpx` (already declared). No new deps.
- Systems: introduces the guarded egress path; tests use a mock inner transport,
  so no real network calls in CI.
