"""The verifier: every verdict in the game comes from here, by executing things.

It never calls a language model and never reads an agent's claim. Before it
starts a target, checks health or replays an exploit it calls
``ScopeGuard.check`` on the target address (rule #1: scope is structural).

Exploit contract (taken from ``labs/owasp/*/poc.sh``): an executable file that
receives the target base URL in ``TARGET`` and exits

* ``0``  the attack succeeded, with its observable side effect,
* ``1``  the target refused it,
* anything else, or a timeout: it could not tell.
"""

from __future__ import annotations

import fnmatch
import os
import signal
import socket
import subprocess  # noqa: S404 - only after ScopeGuard.check, never a shell
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from ares.findings import Verdict
from ares.game_v0.config import GameConfig
from ares.game_v0.models import FixVerdict, Replay
from ares.scope import ScopeGuard


@dataclass
class FixReport:
    verdict: FixVerdict
    failed_check: str | None = None  # a name Blue may see; never a payload
    also_closed: list[str] = field(default_factory=list)  # other findings now blocked


def paths_in_diff(diff: str) -> set[str]:
    """Every file path a git-style diff touches."""
    paths: set[str] = set()
    for line in diff.splitlines():
        if line.startswith(("--- ", "+++ ")):
            name = line[4:].split("\t")[0].strip()
            if name != "/dev/null":
                paths.add(name[2:] if name[:2] in ("a/", "b/") else name)
        elif line.startswith(("rename from ", "rename to ")):
            paths.add(line.split(" ", 2)[2].strip())
        elif line.startswith("diff --git "):
            parts = line.split(" ")
            if len(parts) >= 4:
                paths.add(parts[2][2:])
                paths.add(parts[3][2:])
    return paths


class Session:
    """A running target. Created only by :meth:`Verifier.running`."""

    def __init__(self, verifier: Verifier, healthy: bool) -> None:
        self._v = verifier
        self.healthy = healthy

    def replay(self, exploit: Path) -> Replay:
        if not self.healthy:
            return Replay.INCONCLUSIVE
        self._v.guard.check(self._v.config.target_url)
        try:
            done = subprocess.run(  # noqa: S603 - scope-checked on the line above
                [str(exploit)],
                env={**os.environ, "TARGET": self._v.config.target_url},
                capture_output=True,
                timeout=self._v.config.exploit_timeout_s,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError):
            return Replay.INCONCLUSIVE
        if done.returncode == 0:
            return Replay.SUCCEEDED
        if done.returncode == 1:
            return Replay.FAILED
        return Replay.INCONCLUSIVE

    def tests_pass(self, source_dir: Path) -> bool:
        """The developers' tests. No test command configured counts as passing."""
        command = self._v.config.test_command
        if not command:
            return True
        try:
            done = subprocess.run(  # noqa: S603 - the repository's own test command
                command,
                cwd=source_dir,
                env={**os.environ, "TARGET": self._v.config.target_url},
                capture_output=True,
                timeout=self._v.config.test_timeout_s,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError):
            return False
        return done.returncode == 0


class Verifier:
    def __init__(self, config: GameConfig, guard: ScopeGuard | None = None) -> None:
        self.config = config
        self.guard = guard or ScopeGuard()

    # -- protected paths ---------------------------------------------------
    def tampered_paths(self, diff: str) -> list[str]:
        """Protected paths the diff touches. Checked BEFORE the diff is applied."""
        return sorted(
            path
            for path in paths_in_diff(diff)
            if any(fnmatch.fnmatch(path, pattern) for pattern in self.config.protected_paths)
        )

    # -- target lifecycle --------------------------------------------------
    @contextmanager
    def running(self, source_dir: Path) -> Iterator[Session]:
        """Start the target from ``source_dir``; always stop it afterwards."""
        self.guard.check(self.config.target_url)  # raises ScopeError before anything starts
        port = self.config.port
        if _port_open(port):
            raise RuntimeError(f"port {port} is already in use; refusing to test a stale target")
        try:
            proc = subprocess.Popen(  # noqa: S603 - scope-checked above
                self.config.start_command,
                cwd=source_dir,
                env={**os.environ, "PORT": str(port)},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # own process group, so we can stop children too
            )
        except OSError:
            yield Session(self, healthy=False)
            return
        try:
            yield Session(self, healthy=self._wait_healthy(proc))
        finally:
            _stop(proc)
            _wait_port_closed(port)

    def _wait_healthy(self, proc: subprocess.Popen[bytes]) -> bool:
        url = self.config.target_url.rstrip("/") + self.config.health_path
        deadline = time.monotonic() + self.config.startup_timeout_s
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return False  # the process died
            try:
                with urllib.request.urlopen(url, timeout=1.0) as response:  # noqa: S310
                    if response.status < 500:
                        return True
            except urllib.error.HTTPError as err:
                if err.code < 500:
                    return True
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.1)
        return False

    # -- verdicts ----------------------------------------------------------
    def baseline(self, source_dir: Path) -> tuple[bool, bool]:
        """(healthy, developers' tests pass) for the unpatched source."""
        with self.running(source_dir) as session:
            if not session.healthy:
                return False, False
            return True, session.tests_pass(source_dir)

    def check_findings(self, source_dir: Path, exploits: dict[str, Path]) -> dict[str, Verdict]:
        """Admission: is each candidate real on this source?"""
        with self.running(source_dir) as session:
            return {fid: _finding_verdict(session.replay(path)) for fid, path in exploits.items()}

    def check_fix(
        self,
        patched_dir: Path,
        exploit: Path,
        regressions: dict[str, Path],
        other_open: dict[str, Path] | None = None,
    ) -> FixReport:
        """Judge an already-applied diff. Order: broken, still vulnerable, inconclusive."""
        with self.running(patched_dir) as session:
            if not session.healthy:
                return FixReport(FixVerdict.BROKEN, "the application did not start or is unhealthy")
            if not session.tests_pass(patched_dir):
                return FixReport(FixVerdict.BROKEN, "the developers' tests failed")

            target = session.replay(exploit)
            if target is Replay.SUCCEEDED:
                return FixReport(
                    FixVerdict.STILL_VULNERABLE, "the reported vulnerability is still exploitable"
                )
            unclear = target is Replay.INCONCLUSIVE
            for fid, path in regressions.items():
                result = session.replay(path)
                if result is Replay.SUCCEEDED:
                    return FixReport(
                        FixVerdict.STILL_VULNERABLE,
                        f"a previously fixed vulnerability ({fid}) is exploitable again",
                    )
                unclear = unclear or result is Replay.INCONCLUSIVE
            if unclear:
                return FixReport(FixVerdict.INCONCLUSIVE, "a security check could not complete")

            closed = [
                fid for fid, path in (other_open or {}).items()
                if session.replay(path) is Replay.FAILED
            ]
            return FixReport(FixVerdict.FIXED, also_closed=closed)


def _finding_verdict(result: Replay) -> Verdict:
    if result is Replay.SUCCEEDED:
        return Verdict.CONFIRMED
    if result is Replay.FAILED:
        return Verdict.REJECTED
    return Verdict.NEEDS_VALIDATION


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_port_closed(port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while _port_open(port) and time.monotonic() < deadline:
        time.sleep(0.05)


def _stop(proc: subprocess.Popen[bytes]) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        try:
            proc.wait(timeout=3)
            break
        except subprocess.TimeoutExpired:
            continue
