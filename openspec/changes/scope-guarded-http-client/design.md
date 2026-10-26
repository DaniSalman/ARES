# Design

## Approach

Enforce at the **transport layer**, not via a request event hook, so the check
is structural and runs before any socket work:

```python
class GuardedTransport(httpx.BaseTransport):
    def __init__(self, guard=None, inner=None):
        self.guard = guard or ScopeGuard()
        self.inner = inner or httpx.HTTPTransport()
    def handle_request(self, request):
        self.guard.check(str(request.url))   # raises ScopeError before connecting
        return self.inner.handle_request(request)
```

`guarded_client(guard=None, inner=None, **kwargs)` returns an `httpx.Client`
mounted on a `GuardedTransport`. Callers use it like any `httpx.Client`.

## Why the transport layer

- httpx calls `transport.handle_request` for **every** request it sends,
  including each hop when following redirects. Checking here means a redirect to
  a new host is re-checked — a 302 to `169.254.169.254` is blocked, which is
  exactly the SSRF case we care about.
- The check precedes the inner transport's connection, so no socket opens for an
  out-of-scope host.

## Testing without the network

Inject `httpx.MockTransport` as the `inner` transport. In-scope requests get a
canned response; for the out-of-scope case, a sentinel inner transport asserts it
is never called, proving the guard blocks before delegation. Redirects are tested
by having the mock return a 302 to an out-of-scope `Location` and asserting the
follow-up raises `ScopeError`.

## Key decisions

- **Check the full URL**, not just the host, so `ScopeGuard.extract_host` handles
  ports and IPv6 consistently with the rest of ARES.
- **Sync client first.** An async variant can wrap `httpx.AsyncBaseTransport` the
  same way; add it only when the Red loop needs concurrency.

## Open questions

- None blocking.
