"""Tests for the scope-guarded HTTP exchange primitive (ADR-0018 / red-contact-evidence).

No network: an httpx.MockTransport stands in for the server.
"""

import httpx
import pytest

from ares.findings import ReplayIdentity
from ares.red.http_tool import http_exchange
from ares.scope import ScopeError


def test_in_scope_exchange_attaches_identity_and_is_structured() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["method"] = request.method
        return httpx.Response(200, json={"id": 1})

    ident = ReplayIdentity(label="alice", header_value="Bearer tok_alice")
    ex = http_exchange(
        "get",
        "http://127.0.0.1:3000/rest/basket/1",
        ident,
        transport=httpx.MockTransport(handler),
    )
    assert ex.status == 200 and ex.ok and ex.method == "GET"
    assert seen["auth"] == "Bearer tok_alice"  # credential attached by label
    assert "basket/1" in ex.url


def test_out_of_scope_makes_no_request() -> None:
    called = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        called["n"] += 1
        return httpx.Response(200)

    with pytest.raises(ScopeError):
        http_exchange(
            "GET", "http://evil.example.com/x", None, transport=httpx.MockTransport(handler)
        )
    assert called["n"] == 0  # refused before any I/O


def test_body_is_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="x" * 5000)

    ex = http_exchange(
        "GET",
        "http://127.0.0.1:3000/x",
        None,
        transport=httpx.MockTransport(handler),
        body_cap=100,
    )
    assert len(ex.body) < 200
    assert "truncated" in ex.body


def test_write_method_is_refused_before_io() -> None:
    called = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        called["n"] += 1
        return httpx.Response(200)

    with pytest.raises(ValueError, match="write method"):
        http_exchange(
            "DELETE", "http://127.0.0.1:3000/x", None, transport=httpx.MockTransport(handler)
        )
    assert called["n"] == 0  # refused before any request (RoE §4)
