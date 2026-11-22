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
from dataclasses import dataclass
from pathlib import Path

import httpx

from ares.findings import ReplayIdentity
from ares.red.engine import Target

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
    identities = [
        ReplayIdentity(label="alice", header_value="Bearer tok_alice"),
        ReplayIdentity(label="bob", header_value="Bearer tok_bob"),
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
