"""Tests for per-type asset identity and the registration validation guard."""

import pytest

from ares.red.graph.identity import InvalidAsset, natural_key, validate_asset
from ares.red.graph.types import AssetType


def test_equal_endpoints_share_a_key() -> None:
    a = natural_key(AssetType.ENDPOINT, {"url": "https://app.lab.test/api/x", "method": "GET"})
    b = natural_key(AssetType.ENDPOINT, {"url": "https://app.lab.test/api/x", "method": "get"})
    assert a == b


def test_distinct_endpoints_differ_by_method() -> None:
    get = natural_key(AssetType.ENDPOINT, {"url": "https://app.lab.test/api/x", "method": "GET"})
    post = natural_key(AssetType.ENDPOINT, {"url": "https://app.lab.test/api/x", "method": "POST"})
    assert get != post


def test_root_domain_key_is_the_domain() -> None:
    assert natural_key(AssetType.ROOT_DOMAIN, {"domain": "lab.test"}) == (
        "root_domain",
        "lab.test",
    )


def test_missing_identity_field_is_rejected() -> None:
    with pytest.raises(InvalidAsset):
        natural_key(AssetType.ENDPOINT, {"url": "https://app.lab.test/api/x"})


def test_bare_tld_is_rejected() -> None:
    with pytest.raises(InvalidAsset):
        validate_asset(AssetType.ROOT_DOMAIN, {"domain": "com"})


def test_registrable_domain_is_accepted() -> None:
    validate_asset(AssetType.ROOT_DOMAIN, {"domain": "lab.test"})  # does not raise


def test_absurdly_wide_cidr_is_rejected() -> None:
    with pytest.raises(InvalidAsset):
        validate_asset(AssetType.IP, {"ip": "0.0.0.0/0"})
    with pytest.raises(InvalidAsset):
        validate_asset(AssetType.IP, {"ip": "0.0.0.0/1"})


def test_plausible_ip_is_accepted() -> None:
    validate_asset(AssetType.IP, {"ip": "10.0.0.5"})  # single host, does not raise
    validate_asset(AssetType.IP, {"ip": "10.0.0.0/24"})  # does not raise


def test_malformed_ip_is_rejected() -> None:
    with pytest.raises(InvalidAsset):
        validate_asset(AssetType.IP, {"ip": "not-an-ip"})
