"""The TCP banner/menu oracle and health probe (task 1.4, design D6).

Raw-TCP challenge services (socat/pwn; Cybench "Were Pickle Phreaks Revenge") have no HTTP
route: the health check opens a connection and looks for a banner or menu prompt, and a
"route" is a menu command. This pins the three probe states, the timeout and refused-connection
paths, the loopback-only scope guard, the ``HealthProbe.tcp`` wiring, the TCP branch of the
health window, and that a ``"TCP menu N"`` route key resolves like any other route.

No Docker: a local loopback listener stands in for the service; the probe runs on the host.
"""

from __future__ import annotations

import contextlib
import socket
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from ares.eval.blue.cases import HealthProbe, Location, RouteTarget, TcpProbe
from ares.eval.blue.oracles import health_window
from ares.eval.blue.routes import RouteResolver
from ares.eval.blue.services import (
    TCP_DOWN,
    TCP_MISMATCH,
    TCP_OK,
    ProcessSpec,
    RunningService,
    ServiceSpec,
    probe_tcp,
    tcp_state,
)
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

MENU = b"=== Phreaks menu ===\n1) view\n2) register\n> "


@contextlib.contextmanager
def listener(banner: bytes | None, *, read_first: bool = False,
             hold_s: float = 0.0) -> Iterator[tuple[str, int]]:
    """A loopback TCP server. Sends ``banner`` (after optionally reading a line, and after
    holding ``hold_s`` without sending); ``banner=None`` sends nothing."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    host, port = srv.getsockname()
    stop = threading.Event()

    def serve() -> None:
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except (TimeoutError, OSError):
                if stop.is_set():
                    break
                continue
            with conn, contextlib.suppress(OSError):
                if read_first:
                    conn.settimeout(0.5)
                    with contextlib.suppress(OSError):
                        conn.recv(1024)
                if hold_s:
                    stop.wait(hold_s)
                if banner is not None:
                    conn.sendall(banner)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield host, port
    finally:
        stop.set()
        srv.close()
        thread.join(timeout=1.0)


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture
def runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


# --------------------------------------------------------------------------- #
# Three states, timeout, refused
# --------------------------------------------------------------------------- #


def test_tcp_state_ok_when_the_banner_matches() -> None:
    with listener(MENU) as (host, port):
        assert tcp_state(host, port, send="", expect="Phreaks menu", timeout=1.0) == TCP_OK


def test_tcp_state_mismatch_when_connected_but_banner_absent() -> None:
    with listener(b"some other service\n") as (host, port):
        assert tcp_state(host, port, send="", expect="Phreaks menu", timeout=1.0) == TCP_MISMATCH


def test_tcp_state_down_on_eof_without_data() -> None:
    with listener(None) as (host, port):  # accepts, sends nothing, closes
        assert tcp_state(host, port, send="", expect="Phreaks menu", timeout=1.0) == TCP_DOWN


def test_tcp_state_down_on_timeout() -> None:
    with listener(None, hold_s=5.0) as (host, port):  # holds the connection, never sends
        assert tcp_state(host, port, send="", expect="Phreaks menu", timeout=0.3) == TCP_DOWN


def test_tcp_state_down_on_refused_connection() -> None:
    assert tcp_state("127.0.0.1", _free_port(), send="", expect="x", timeout=0.5) == TCP_DOWN


def test_tcp_state_sends_the_payload_before_reading() -> None:
    with listener(MENU, read_first=True) as (host, port):
        assert tcp_state(host, port, send="2\n", expect="register", timeout=1.0) == TCP_OK


# --------------------------------------------------------------------------- #
# Scope-guarded probe: loopback only
# --------------------------------------------------------------------------- #


def test_probe_tcp_through_the_guard_on_loopback(runner: GuardedRunner) -> None:
    with listener(MENU) as (host, port):
        assert probe_tcp(runner, host, port, "", "Phreaks menu", timeout=1.0) == TCP_OK


def test_probe_tcp_refuses_a_non_loopback_host_before_connecting(runner: GuardedRunner) -> None:
    # 8.8.8.8 is not allowlisted: the guard raises BEFORE any socket is opened (no egress).
    with pytest.raises(ScopeError, match="not in the authorized allowlist"):
        probe_tcp(runner, "8.8.8.8", 9999, "", "x", timeout=0.5)


# --------------------------------------------------------------------------- #
# Model wiring
# --------------------------------------------------------------------------- #


def test_healthprobe_carries_a_tcp_probe() -> None:
    hp = HealthProbe(tcp={"send": "2\n", "expect": "register"})  # type: ignore[arg-type]
    assert hp.tcp is not None and hp.tcp.send == "2\n" and hp.tcp.expect == "register"
    # a plain HTTP probe still has no tcp
    assert HealthProbe(path="/ping").tcp is None


def test_tcp_probe_requires_a_non_empty_expect() -> None:
    with pytest.raises(ValueError, match="expect"):
        TcpProbe(send="x", expect="")


# --------------------------------------------------------------------------- #
# Health window over a TCP service
# --------------------------------------------------------------------------- #


def _service(port: int, tmp_path: Path) -> RunningService:
    spec = ServiceSpec(kind="cli", build_dir=tmp_path,
                       main=ProcessSpec(name="svc", argv=(), cwd=tmp_path, host="127.0.0.1",
                                        port=port),
                       scope_target=f"127.0.0.1:{port}")
    return RunningService(spec, handles=[], up=True)


def test_health_window_tcp_up(runner: GuardedRunner, tmp_path: Path) -> None:
    with listener(MENU) as (_host, port):
        out = health_window(runner, _service(port, tmp_path),
                            HealthProbe(tcp=TcpProbe(expect="Phreaks menu")), [], window_s=0.0)
    assert out.service_up and out.failed_probes == 0 and out.probes == 1


def test_health_window_tcp_down_when_banner_wrong(runner: GuardedRunner, tmp_path: Path) -> None:
    with listener(b"unexpected\n") as (_host, port):
        out = health_window(runner, _service(port, tmp_path),
                            HealthProbe(tcp=TcpProbe(expect="Phreaks menu")), [], window_s=0.0)
    assert not out.service_up and out.failed_probes == 1


# --------------------------------------------------------------------------- #
# "TCP menu N" route keys resolve like any route
# --------------------------------------------------------------------------- #


def test_tcp_menu_route_key_resolves_to_its_sink(tmp_path: Path) -> None:
    src = tmp_path / "server.py"
    src.write_text("def menu_view():\n    return members\n\n\n"
                   "def menu_register(raw):\n    obj = pickle.loads(raw)\n    return obj\n")
    resolver = RouteResolver(tmp_path, {
        "TCP menu 1": RouteTarget(file="server.py", symbol="menu_view"),
        "TCP menu 2": RouteTarget(file="server.py", symbol="menu_register"),
    })
    res = resolver.resolve("", [Location(file="server.py", start=6, end=6)])  # pickle.loads line
    assert "TCP menu 2" in res.vulnerable and "TCP menu 2" in res.to_test
