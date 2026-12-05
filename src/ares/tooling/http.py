"""Scope-guarded outbound HTTP (capability: outbound-http).

All HTTP that ARES sends to a target goes through :func:`guarded_client`, whose
transport scope-checks every request's URL via the allowlist guard BEFORE a
connection is opened. An out-of-scope host raises :class:`~ares.scope.ScopeError`
and nothing connects — including when following a redirect to a new host, which
is exactly the SSRF case we must not let the client itself fall for.
"""

from __future__ import annotations

import httpx

from ares.scope import ScopeGuard


class GuardedTransport(httpx.BaseTransport):
    """An httpx transport that enforces the scope allowlist before connecting.

    Wraps an inner transport (a real :class:`httpx.HTTPTransport` by default; a
    :class:`httpx.MockTransport` in tests). ``handle_request`` is invoked by httpx
    for every request it sends, including each hop of a redirect chain, so the
    check applies uniformly and a redirect cannot escape the allowlist.
    """

    def __init__(
        self,
        guard: ScopeGuard | None = None,
        inner: httpx.BaseTransport | None = None,
    ) -> None:
        self.guard = guard or ScopeGuard()
        self.inner = inner or httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # Raises ScopeError before the inner transport opens any connection.
        self.guard.check(str(request.url))
        return self.inner.handle_request(request)

    def close(self) -> None:
        self.inner.close()


def guarded_client(
    guard: ScopeGuard | None = None,
    inner: httpx.BaseTransport | None = None,
    **kwargs: object,
) -> httpx.Client:
    """Return an :class:`httpx.Client` whose every request is scope-checked.

    Extra keyword arguments are passed through to :class:`httpx.Client` (e.g.
    ``timeout``, ``follow_redirects``, ``headers``).
    """
    return httpx.Client(transport=GuardedTransport(guard, inner), **kwargs)  # type: ignore[arg-type]
