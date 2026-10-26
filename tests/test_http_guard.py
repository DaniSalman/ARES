"""Tests for the scope-guarded HTTP client (capability: outbound-http)."""

import httpx
import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.http import GuardedTransport, guarded_client


def _guard() -> ScopeGuard:
    return ScopeGuard(load_allowlist("localhost,127.0.0.1"))


def test_in_scope_request_reaches_inner() -> None:
    inner = httpx.MockTransport(lambda req: httpx.Response(200, text="ok"))
    with guarded_client(_guard(), inner) as client:
        resp = client.get("http://localhost:3000/rest/products")
    assert resp.status_code == 200
    assert resp.text == "ok"


def test_out_of_scope_request_blocked_before_connect() -> None:
    called = {"n": 0}

    def _sentinel(req: httpx.Request) -> httpx.Response:
        called["n"] += 1
        raise AssertionError("inner transport must not be called for an out-of-scope host")

    inner = httpx.MockTransport(_sentinel)
    with guarded_client(_guard(), inner) as client:
        with pytest.raises(ScopeError):
            client.get("http://evil.com/")
    assert called["n"] == 0


def test_metadata_endpoint_blocked() -> None:
    # Classic SSRF pivot — cloud metadata IP must be denied.
    inner = httpx.MockTransport(lambda req: httpx.Response(200, text="secrets"))
    with guarded_client(_guard(), inner) as client:
        with pytest.raises(ScopeError):
            client.get("http://169.254.169.254/latest/meta-data/")


def test_redirect_to_out_of_scope_is_blocked() -> None:
    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "localhost":
            return httpx.Response(302, headers={"Location": "http://evil.com/stolen"})
        raise AssertionError("must not reach the out-of-scope redirect target")

    inner = httpx.MockTransport(_handler)
    with guarded_client(_guard(), inner, follow_redirects=True) as client:
        with pytest.raises(ScopeError):
            client.get("http://localhost:3000/go")


def test_transport_close_delegates() -> None:
    closed = {"v": False}

    class _Inner(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            return httpx.Response(204)

        def close(self) -> None:
            closed["v"] = True

    t = GuardedTransport(_guard(), _Inner())
    t.close()
    assert closed["v"] is True
