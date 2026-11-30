"""Scope must be decided BEFORE any outbound request for a configured target (QA finding #1)."""

import pytest

from ares.red import targets
from ares.red.targets import juice_shop_target
from ares.scope import ScopeError


def test_out_of_scope_health_check_makes_no_request(monkeypatch) -> None:
    calls: list = []

    def _fake_get(*args, **kwargs):  # must never be reached for an out-of-scope target
        calls.append(args)
        return object()

    monkeypatch.setattr(targets.httpx, "get", _fake_get)
    with pytest.raises(ScopeError):
        juice_shop_target("http://evil.example.com:3000", health_check=True)
    assert calls == []  # the scope guard refused before a single request left


def test_in_scope_health_check_runs(monkeypatch) -> None:
    seen: list = []

    def _fake_get(url, **kwargs):
        seen.append(url)
        return object()

    monkeypatch.setattr(targets.httpx, "get", _fake_get)
    ctx = juice_shop_target("http://127.0.0.1:3000", health_check=True)
    assert ctx.target.host == "127.0.0.1"
    assert seen  # an allowlisted target's health probe is allowed to run
