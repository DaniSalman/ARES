"""QA round 6: static adversarial checks of the deployment (no build, no Docker).

Bugs are ``xfail(strict=True, reason="QA6-<n>")``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


def _compose() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def _services() -> dict[str, Any]:
    return _compose().get("services") or {}


def test_no_service_escapes_the_loopback_port_rule() -> None:
    """host networking or privileged mode would bypass the 127.0.0.1 port bindings."""
    for name, svc in _services().items():
        assert svc.get("network_mode") not in ("host",), name
        assert not svc.get("privileged"), name
        assert "NET_ADMIN" not in (svc.get("cap_add") or []), name
        for port in svc.get("ports") or []:
            if isinstance(port, dict):
                assert port.get("host_ip") == "127.0.0.1", (name, port)
            else:
                assert re.fullmatch(r"127\.0\.0\.1:\d+:\d+(/tcp|/udp)?", str(port)), (name, port)


def test_no_service_mounts_the_docker_socket_or_host_root() -> None:
    for name, svc in _services().items():
        for vol in svc.get("volumes") or []:
            src = vol if isinstance(vol, str) else str(vol.get("source", ""))
            assert "docker.sock" not in src, name
            assert not src.startswith("/:") and src != "/", name


def test_only_the_cli_service_gets_the_env_file() -> None:
    """Juice Shop (arm-attacked, intentionally vulnerable) and the telemetry services
    must never receive the model API key."""
    for name, svc in _services().items():
        if name != "ares":
            assert "env_file" not in svc, name
            env = svc.get("environment") or {}
            keys = env if isinstance(env, dict) else [e.split("=")[0] for e in env]
            assert not any("KEY" in k or "TOKEN" in k for k in keys), name


def test_the_makefile_never_renders_or_prints_env() -> None:
    mk = (ROOT / "Makefile").read_text()
    for ln in mk.splitlines():
        if "compose" in ln and " config" in ln:
            assert "--quiet" in ln or "--no-interpolate" in ln, ln
        assert not re.search(r"(^|[;&|\s])(cat|echo|printenv|env)\s[^\n]*\.env\b", ln), ln
        assert not re.search(r"\bprintenv\b|\benv\s*$|set -x", ln), ln
    # the scan exports tracked files only (git archive), so .env never reaches scanners
    assert "git archive HEAD" in mk


def test_dockerignore_keeps_env_out_after_every_negation() -> None:
    lines = [ln.strip() for ln in (ROOT / ".dockerignore").read_text().splitlines()
             if ln.strip() and not ln.startswith("#")]
    last_neg = max(i for i, ln in enumerate(lines) if ln.startswith("!"))
    tail = lines[last_neg + 1:]
    assert {".env", "**/.env"} <= set(tail)  # later rules win in .dockerignore


@pytest.mark.xfail(strict=True, reason="QA6-4: /out (the ares-out named volume) does not "
                   "exist in the image, so Docker creates it root-owned and the non-root "
                   "user 10001 cannot write the ledger, reports or store")
def test_the_out_volume_is_writable_by_the_runtime_user() -> None:
    df = (ROOT / "Dockerfile").read_text()
    runtime = df.split(" AS runtime", 1)[1]
    assert re.search(r"(mkdir[^\n]*/out[\s\S]*chown[^\n]*10001[^\n]*/out)|"
                     r"(install -d[^\n]*-o 10001[^\n]*/out)", runtime)
