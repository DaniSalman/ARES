"""Tests for the structural scope guard — the control that keeps ARES in bounds."""

import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.scope.guard import extract_host


@pytest.fixture
def guard() -> ScopeGuard:
    # localhost family + a hostname + a private /24
    return ScopeGuard(load_allowlist("localhost,127.0.0.1,::1,juice-shop.local,10.0.0.0/24"))


@pytest.mark.parametrize(
    "target",
    [
        "http://localhost:3000/rest/products",
        "localhost",
        "127.0.0.1",
        "127.0.0.1:3000",
        "http://juice-shop.local/",
        "JUICE-SHOP.LOCAL",            # case-insensitive
        "10.0.0.42",                   # inside the allowed /24
        "http://[::1]:3000/",          # bracketed IPv6
    ],
)
def test_allows_in_scope(guard: ScopeGuard, target: str) -> None:
    assert guard.is_allowed(target)
    assert guard.check(target)  # does not raise


@pytest.mark.parametrize(
    "target",
    [
        "http://example.com/",
        "evil.com",
        "169.254.169.254",             # cloud metadata — classic SSRF pivot, must be denied
        "10.0.1.5",                    # outside the allowed /24
        "http://localhost.evil.com/",  # suffix trick, not an exact match
        "8.8.8.8",
    ],
)
def test_denies_out_of_scope(guard: ScopeGuard, target: str) -> None:
    assert not guard.is_allowed(target)
    with pytest.raises(ScopeError):
        guard.check(target)


def test_hostname_is_not_resolved_to_ip(guard: ScopeGuard) -> None:
    # A hostname that is NOT literally on the allowlist is denied even though it
    # may resolve to an allowed IP — this is the DNS-rebinding guard.
    with pytest.raises(ScopeError):
        guard.check("http://attacker-controlled-name.test/")


def test_empty_target_is_refused(guard: ScopeGuard) -> None:
    with pytest.raises(ScopeError):
        guard.check("   ")


def test_default_allowlist_is_local_only() -> None:
    g = ScopeGuard(load_allowlist())  # default
    assert g.is_allowed("localhost")
    assert g.is_allowed("127.0.0.1")
    assert not g.is_allowed("example.com")


def test_extract_host_variants() -> None:
    assert extract_host("http://a.b:3000/x?y=1") == "a.b"
    assert extract_host("a.b:3000") == "a.b"
    assert extract_host("[::1]:3000") == "::1"
    assert extract_host("::1") == "::1"
