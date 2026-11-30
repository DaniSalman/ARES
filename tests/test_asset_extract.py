"""Tests for the pure asset extractor (ADR-0016 / DP1-A, wire-artex-asset-graph)."""

from ares.red.graph.asset_extract import extract_assets
from ares.red.graph.types import AssetType


def _by_type(regs) -> dict:
    out: dict = {}
    for r in regs:
        out.setdefault(r.asset_type, []).append(r.attrs)
    return out


def test_plain_curl_yields_endpoint_service_host_domain() -> None:
    regs = extract_assets(
        "curl -sS https://api.example.com/users/1", target="https://api.example.com"
    )
    by = _by_type(regs)
    ep = by[AssetType.ENDPOINT][0]
    assert ep["url"] == "https://api.example.com/users/1"
    assert ep["method"] == "GET"
    assert {"url": "https://api.example.com"} in by[AssetType.SERVICE]
    assert {"host": "api.example.com"} in by[AssetType.SUBDOMAIN]
    assert {"domain": "example.com"} in by[AssetType.ROOT_DOMAIN]


def test_dash_x_sets_method() -> None:
    regs = extract_assets("curl -X POST https://h.example.com/login -d user=a")
    ep = [r.attrs for r in regs if r.asset_type is AssetType.ENDPOINT][0]
    assert ep["method"] == "POST"


def test_data_flag_implies_post() -> None:
    regs = extract_assets("curl https://h.example.com/login --data 'x=1'")
    ep = [r.attrs for r in regs if r.asset_type is AssetType.ENDPOINT][0]
    assert ep["method"] == "POST"


def test_multiple_literal_urls_yield_each_endpoint_but_dedup_service() -> None:
    cmd = "curl https://api.example.com/doc/1 ; curl https://api.example.com/doc/2"
    regs = extract_assets(cmd)
    eps = sorted(r.attrs["url"] for r in regs if r.asset_type is AssetType.ENDPOINT)
    assert eps == ["https://api.example.com/doc/1", "https://api.example.com/doc/2"]
    # The enclosing service is registered once, not per URL.
    services = [r for r in regs if r.asset_type is AssetType.SERVICE]
    assert len(services) == 1


def test_ip_host_registers_ip_not_domain() -> None:
    regs = extract_assets(
        "curl http://127.0.0.1:3000/rest/basket/1", target="http://127.0.0.1:3000"
    )
    by = _by_type(regs)
    assert {"ip": "127.0.0.1"} in by[AssetType.IP]
    assert AssetType.SUBDOMAIN not in by
    assert AssetType.ROOT_DOMAIN not in by
    ep = by[AssetType.ENDPOINT][0]
    assert ep["url"] == "http://127.0.0.1:3000/rest/basket/1"


def test_no_url_registers_service_not_endpoint() -> None:
    # A command that names no URL gives service/host context from the target, but NEVER a
    # fabricated endpoint it did not contact (QA finding #3b).
    regs = extract_assets("echo leaked-doc-2", target="http://127.0.0.1:4001")
    by = _by_type(regs)
    assert {"url": "http://127.0.0.1:4001"} in by[AssetType.SERVICE]
    assert {"ip": "127.0.0.1"} in by[AssetType.IP]
    assert AssetType.ENDPOINT not in by


def test_status_from_observation_enriches_endpoint() -> None:
    regs = extract_assets(
        "curl -i http://127.0.0.1:3000/x", observation="HTTP/1.1 200 OK\nContent-Type: json"
    )
    ep = [r.attrs for r in regs if r.asset_type is AssetType.ENDPOINT][0]
    assert ep.get("status") == "200"


def test_garbage_command_yields_nothing() -> None:
    assert extract_assets("ls -la /tmp && whoami") == []
    assert extract_assets("") == []
