"""The scope-guarded subprocess runner.

The single execution chokepoint for ARES: every external tool invocation against
a target goes through :meth:`GuardedRunner.run`, which resolves the target host
and passes it through the scope guard BEFORE any process is spawned. An
out-of-scope target raises :class:`~ares.scope.ScopeError` and nothing runs.

Tool output is captured and returned as data, never interpreted or executed.
Execution is time-bounded and the captured output is size-bounded. Every scope
decision (allow/deny) is recorded to an injectable audit sink.

The body follows the design of ``origin/tooling/task/scope-guarded-runner``
(commit f060e29), with one addition: the child runs in its own process group,
and a timeout kills the whole group, so a PoC script's background servers can
never outlive it.
"""

from __future__ import annotations

import os
import signal
import subprocess  # noqa: S404 - this is the one audited place ARES executes tools
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ares.scope import ScopeError, ScopeGuard

# Default cap on captured stdout/stderr (characters), so a noisy tool cannot
# exhaust memory. Overridable per runner.
DEFAULT_MAX_OUTPUT = 4 * 1024 * 1024


@dataclass
class ToolResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float = 0.0
    timed_out: bool = False


@dataclass(frozen=True)
class ScopeDecision:
    """An audit record of one scope check."""

    target: str
    allowed: bool
    reason: str = ""


def _as_text(data: str | bytes | None) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return data


class GuardedRunner:
    """Runs external tools only after the target passes the scope guard.

    :param guard: the scope guard (defaults to one built from the env allowlist).
    :param on_decision: optional callback invoked with each :class:`ScopeDecision`.
        Decisions are also kept in ``self.audit_log``.
    :param max_output: cap on captured stdout/stderr length.
    """

    def __init__(
        self,
        guard: ScopeGuard | None = None,
        *,
        on_decision: Callable[[ScopeDecision], None] | None = None,
        max_output: int = DEFAULT_MAX_OUTPUT,
    ) -> None:
        self.guard = guard or ScopeGuard()
        self.on_decision = on_decision
        self.max_output = max_output
        self.audit_log: list[ScopeDecision] = []

    def _record(self, decision: ScopeDecision) -> None:
        self.audit_log.append(decision)
        if self.on_decision is not None:
            self.on_decision(decision)

    def _truncate(self, text: str) -> str:
        if len(text) <= self.max_output:
            return text
        return text[: self.max_output] + "\n...[truncated by ARES GuardedRunner]"

    def run(
        self,
        argv: list[str],
        *,
        target: str,
        timeout: float = 120.0,
        cwd: str | Path | None = None,
        env: dict[str, str] | None = None,
    ) -> ToolResult:
        """Scope-check ``target``, then run ``argv``.

        Raises :class:`ScopeError` (before spawning anything) if ``target`` is not
        on the allowlist. ``argv`` is executed with ``shell=False`` (no shell
        interpolation); the caller builds the argument list explicitly. A timeout
        is returned as a ``ToolResult`` with ``timed_out=True``, not raised.
        """
        # 1. Scope check FIRST: unconditional, before any process is created.
        try:
            host = self.guard.check(target)
        except ScopeError as exc:
            self._record(ScopeDecision(target=target, allowed=False, reason=str(exc)))
            raise
        self._record(ScopeDecision(target=target, allowed=True, reason=f"-> {host}"))

        # 2. Execute in a new process group. shell=False + argv list avoids injection.
        start = time.monotonic()
        proc = subprocess.Popen(  # noqa: S603 - argv list, shell=False, scope-checked above
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
            env=env,
            start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._kill_group(proc)
            stdout, stderr = proc.communicate()
            return ToolResult(
                argv=argv,
                returncode=-1,
                stdout=self._truncate(_as_text(stdout)),
                stderr=self._truncate(_as_text(stderr)),
                duration_s=time.monotonic() - start,
                timed_out=True,
            )

        return ToolResult(
            argv=argv,
            returncode=proc.returncode,
            stdout=self._truncate(_as_text(stdout)),
            stderr=self._truncate(_as_text(stderr)),
            duration_s=time.monotonic() - start,
            timed_out=False,
        )

    @staticmethod
    def _kill_group(proc: subprocess.Popen[str]) -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
