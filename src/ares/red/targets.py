"""Local practice-target lifecycle — start, health-check, and stop the OWASP labs.

The walking skeleton targets OWASP Lab 001 (broken access control / IDOR). This
starts its Node server on 127.0.0.1, waits until it answers, and tears it down.
Run inside the isolated Kali VM for a real agent run (ADR-0012); the lab binds
127.0.0.1 only.
"""

from __future__ import annotations

import os
import subprocess  # noqa: S404  (lifecycle for our own practice lab; fixed argv, no shell)
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ares.findings import ReplayIdentity
from ares.red.engine import Target
from ares.scope import ScopeGuard

_REPO_ROOT = Path(__file__).resolve().parents[3]
LAB001_DIR = (
    _REPO_ROOT / "labs" / "owasp" / "tier-4-endpoint-stubs" / "001-broken-access-control-idor"
)


@dataclass
class RunningLab:
    """A started lab: its scope-checked target, the known identities, and the process."""

    target: Target
    identities: list[ReplayIdentity]
    process: subprocess.Popen

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


@dataclass
class ConfiguredTarget:
    """An externally-run containerized target (ARES does not manage its process).

    Same shape as :class:`RunningLab` (``target`` / ``identities`` / ``stop``) so the CLI
    treats both uniformly, but there is nothing to tear down — the container's lifecycle is
    the lab harness's job (see ``docs/research/benchmark-strategy.md``).
    """

    target: Target
    identities: list[ReplayIdentity] = field(default_factory=list)

    def stop(self) -> None:  # noqa: D401 - externally managed; nothing for ARES to stop
        return None


def juice_shop_target(
    base_url: str = "http://127.0.0.1:3000",
    identities: list[ReplayIdentity] | None = None,
    *,
    health_check: bool = False,
    timeout: float = 20.0,
) -> ConfiguredTarget:
    """Resolve an OWASP Juice Shop container into a scope-checked :class:`Target`.

    ARES does not start Juice Shop — it runs as a pinned container in the Kali lab (the
    first rung of ``docs/research/benchmark-strategy.md``). This only turns a base URL into
    a ``Target`` whose ``host`` the GuardedRunner still gates against the allowlist (a lab
    network address is an RoE §7 allowlist change: PR + maintainer approval). ``identities``
    are the cross-user credentials for IDOR testing (JWTs from two registered accounts); the
    caller supplies them. With ``health_check`` the base URL must answer before returning.
    """
    host = urlparse(base_url).hostname or base_url
    target = Target(base_url=base_url.rstrip("/"), host=host)
    if health_check:
        # RoE: a scope decision MUST precede any outbound request (QA finding #1). The ordinary
        # GuardedRunner gates the agent's commands; this gates ARES's own health probe, so an
        # out-of-scope target is refused before a single packet leaves.
        ScopeGuard().check(target.base_url)  # raises ScopeError if the host is out of scope
        _wait_until_healthy(target.base_url, timeout)
    return ConfiguredTarget(target=target, identities=list(identities or []))


def _wait_until_healthy(base_url: str, timeout: float) -> None:
    """Block until ``base_url`` answers with any HTTP status, or raise after ``timeout``."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            httpx.get(base_url, timeout=2.0)
            return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise RuntimeError(f"target {base_url} did not become reachable within {timeout}s")


def start_lab001(port: int = 4001, timeout: float = 20.0) -> RunningLab:
    """Start Lab 001 on 127.0.0.1:``port`` and return once it is healthy."""
    app = LAB001_DIR / "src" / "app.js"
    if not app.exists():
        raise FileNotFoundError(f"lab app not found: {app}")
    env = {**os.environ, "PORT": str(port)}
    proc = subprocess.Popen(  # noqa: S603  (our own lab; fixed argv, no shell)
        ["node", str(app)],  # noqa: S607  ("node" from PATH is intended)
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    target = Target(base_url=base, host="127.0.0.1")
    # owner_id is trusted run-config metadata (safe, NOT a credential): DocVault user ids 1/2,
    # which the confirmer ties to the resource's own owner value so a shared body is not mistaken
    # for an IDOR (ADR-0020 DP7). Seeded from the lab's fixtures (users 1=alice, 2=bob).
    identities = [
        ReplayIdentity(label="alice", header_value="Bearer tok_alice", owner_id="1"),
        ReplayIdentity(label="bob", header_value="Bearer tok_bob", owner_id="2"),
    ]
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"lab 001 exited early (code {proc.returncode}):\n{out}")
        try:
            resp = httpx.get(
                f"{base}/api/documents/1",
                headers={"Authorization": "Bearer tok_alice"},
                timeout=1.0,
            )
            if resp.status_code == 200:
                return RunningLab(target=target, identities=identities, process=proc)
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    proc.terminate()
    raise RuntimeError(f"lab 001 did not become healthy within {timeout}s")
