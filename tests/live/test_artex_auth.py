"""R09 live: ARTEX JWT login + instance verification (contract pinned to server/auth.go)."""

from __future__ import annotations

import httpx
import pytest

from ares.live.artex_auth import ArtexAuthError, login, password_from_env, verify_instance

_BASE = "http://localhost:18787"


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url=_BASE)


def test_login_posts_username_password_and_returns_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/auth/login"
        assert request.method == "POST"
        import json
        body = json.loads(request.content)
        assert body == {"username": "ARTEX", "password": "s3cret"}
        # ARTEX's CSRF guard wants a same-origin POST.
        assert request.headers.get("Sec-Fetch-Site") == "same-origin"
        return httpx.Response(200, json={"token": "jwt-abc"})

    assert login(_BASE, "s3cret", client=_client(handler)) == "jwt-abc"


def test_wrong_credentials_raise_a_clear_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Incorrect username or password"})

    with pytest.raises(ArtexAuthError, match="rejected the credentials"):
        login(_BASE, "nope", client=_client(handler))


def test_rate_limit_is_surfaced_not_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, headers={"Retry-After": "30"}, json={"error": "Too many"})

    with pytest.raises(ArtexAuthError, match="rate-limited; retry after 30"):
        login(_BASE, "x", client=_client(handler))
    assert calls["n"] == 1  # one attempt, no retry loop against the real endpoint


def test_uninitialised_password_is_explained() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "Password not initialized"})

    with pytest.raises(ArtexAuthError, match="not initialised"):
        login(_BASE, "x", client=_client(handler))


def test_missing_token_in_response_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"not_a_token": True})

    with pytest.raises(ArtexAuthError, match="no token"):
        login(_BASE, "x", client=_client(handler))


def test_verify_instance_reads_revision_and_variant_best_effort() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer jwt-abc"
        return httpx.Response(200, json={
            "revision": "e38f58d46ef25c8a1929e9ff4809b9fad793e139",
            "worker_prompt_variant": "stock",
            "traffic_capture": True, "agent_traffic_binding": False,
        })

    info = verify_instance(_BASE, "jwt-abc", client=_client(handler))
    assert info.revision_matches_pin is True
    assert info.worker_prompt_variant == "stock"
    assert info.traffic_capture is True and info.agent_traffic_binding is False


def test_verify_instance_rejected_token_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Unauthorized"})

    with pytest.raises(ArtexAuthError, match="rejected the token"):
        verify_instance(_BASE, "stale", client=_client(handler))


def test_password_from_env_requires_the_variable() -> None:
    with pytest.raises(ArtexAuthError, match="ARTEX_PASSWORD is not set"):
        password_from_env({})
    assert password_from_env({"ARTEX_PASSWORD": "pw"}) == "pw"
