"""Reproducible deployment (add-agentops-devsecops-deploy 3.1/3.2): loopback-only,
digest-pinned compose stack; pinned, non-root Dockerfile; hashed lock; Makefile."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


def port_problems(compose: dict[str, Any]) -> list[str]:
    out = []
    for name, svc in (compose.get("services") or {}).items():
        for port in svc.get("ports") or []:
            spec = port if isinstance(port, str) else f"{port.get('host_ip', '')}:" \
                f"{port.get('published', '')}:{port.get('target', '')}"
            if not str(spec).startswith("127.0.0.1:"):
                out.append(f"{name}: {spec}")
    return out


def image_problems(compose: dict[str, Any]) -> list[str]:
    out = []
    for name, svc in (compose.get("services") or {}).items():
        image = svc.get("image")
        if "build" in svc:
            continue  # built here from the pinned Dockerfile
        if not image or not DIGEST.search(image) or image.split("@")[0].endswith(":latest"):
            out.append(f"{name}: {image}")
    return out


def _compose() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_every_published_port_is_loopback_only() -> None:
    assert port_problems(_compose()) == []
    ports = {p for s in _compose()["services"].values() for p in s.get("ports") or []}
    assert "127.0.0.1:3000:3000" in ports


def test_every_image_is_pinned_by_digest() -> None:
    assert image_problems(_compose()) == []


@pytest.mark.parametrize("port", ["3000:3000", "0.0.0.0:3000:3000", "[::]:3000:3000",
                                  {"published": 3000, "target": 3000}])
def test_an_open_port_fails(port: Any) -> None:
    assert port_problems({"services": {"x": {"ports": [port]}}}) != []


@pytest.mark.parametrize("image", ["bkimminich/juice-shop", "bkimminich/juice-shop:latest",
                                   "bkimminich/juice-shop:v20.3.0", None])
def test_a_floating_image_fails(image: str | None) -> None:
    assert image_problems({"services": {"x": {"image": image}}}) != []


def test_services_and_profiles() -> None:
    svcs = _compose()["services"]
    ares = svcs["ares"]
    assert ".:/repo:ro" in ares["volumes"] and any(v.endswith(":/out") for v in ares["volumes"])
    assert ares["env_file"] == [{"path": ".env", "required": False}]
    assert svcs["otel-collector"]["profiles"] == ["observability"]
    assert svcs["jaeger"]["profiles"] == ["observability"]
    assert "profiles" not in svcs["juice-shop"]


def test_dockerfile_is_pinned_multistage_and_non_root() -> None:
    text = (ROOT / "Dockerfile").read_text()
    froms = [ln for ln in text.splitlines() if ln.startswith("FROM ")]
    assert len(froms) >= 2
    for ln in froms:
        image = ln.split()[1]
        assert DIGEST.search(image), ln
    final = text[text.rindex("FROM "):]
    users = re.findall(r"^USER\s+(\S+)", final, re.M)
    assert users and users[-1].split(":")[0] not in ("root", "0")
    assert "--require-hashes" in text and ".env" not in text.replace(".env is never", "")


def test_dockerignore_excludes_env() -> None:
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".env" in lines and ".env.*" in lines and "**/.env" in lines


def test_lock_is_fully_hashed() -> None:
    text = (ROOT / "requirements.lock").read_text()
    reqs = re.findall(r"^([A-Za-z0-9_.\-]+)==\S+", text, re.M)
    assert len(reqs) > 50
    blocks = re.split(r"\n(?=[A-Za-z0-9_.\-]+==)", text)
    for block in blocks:
        if re.match(r"[A-Za-z0-9_.\-]+==", block):
            assert "--hash=sha256:" in block, block.splitlines()[0]
    for need in ("litellm", "langgraph", "sqlalchemy", "alembic", "setuptools", "wheel",
                 "opentelemetry-exporter-otlp"):
        assert any(r.lower() == need for r in reqs), need


def test_makefile_targets() -> None:
    text = (ROOT / "Makefile").read_text()
    for target in ("build", "config", "eval-dev", "scan", "up", "down", "lock"):
        assert re.search(rf"^{re.escape(target)}:", text, re.M), target
    assert "@sha256:" in text and "--redact" in text
    # A compose render inlines .env (the API key): the Makefile only ever validates.
    for ln in text.splitlines():
        if "compose" in ln and " config" in ln:
            assert "--quiet" in ln, ln


def test_collector_forwards_to_jaeger() -> None:
    cfg = yaml.safe_load((ROOT / "deploy" / "otel-collector.yaml").read_text())
    assert cfg["exporters"]["otlp/jaeger"]["endpoint"] == "jaeger:4317"
    assert cfg["service"]["pipelines"]["traces"]["exporters"] == ["otlp/jaeger"]
