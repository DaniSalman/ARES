"""The scope-guarded subprocess runner.

The single execution chokepoint for ARES: every external tool invocation against
a target goes through :meth:`GuardedRunner.run`, which resolves the target host
and passes it through the scope guard BEFORE any process is spawned. An
out-of-scope target raises :class:`~ares.scope.ScopeError` and nothing runs.

Tool output is captured and returned as data, never interpreted or executed.
Execution is time-bounded and the captured output is size-bounded. Every scope
decision (allow/deny) is recorded to an injectable audit sink. Implements the
`tool-execution` capability (openspec/specs/tool-execution).

The body follows the design of ``origin/tooling/task/scope-guarded-runner``
(commit f060e29), with these additions:

- the child runs in its own process group, and the whole group is killed on
  timeout and again after a normal exit, so a PoC's background servers never
  outlive it;
- the child gets a minimal, sanitised environment (see :func:`sanitized_env`):
  no proxies, no caller variable unless explicitly allowed, npm forced offline.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess  # noqa: S404 - this is the one audited place ARES executes tools
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from ares.scope import ScopeError, ScopeGuard

# Default cap on captured stdout/stderr (characters), so a noisy tool cannot
# exhaust memory. Overridable per runner.
DEFAULT_MAX_OUTPUT = 4 * 1024 * 1024

# Seconds to wait for pipes to drain after killing a timed-out process group.
DRAIN_TIMEOUT_S = 5.0

# Variables inherited from the parent environment by default.
BASE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
# Added on Windows only: child processes (and Python itself) need them to start.
WINDOWS_BASE_ENV_KEYS = ("SYSTEMROOT", "COMSPEC", "PATHEXT")
LOCAL_NO_PROXY = "localhost,127.0.0.1,::1"
_SECRET_RE = re.compile(r"KEY|TOKEN|SECRET", re.IGNORECASE)


def _is_proxy_var(name: str) -> bool:
    return name.lower().endswith("_proxy")


class EnvRefusedError(ValueError):
    """A caller passed an environment variable that is not explicitly allowed."""


def base_env_keys(os_name: str | None = None) -> tuple[str, ...]:
    """Keys inherited from the parent: :data:`BASE_ENV_KEYS`, plus the Windows set on nt."""
    nt = (os_name or os.name) == "nt"
    return BASE_ENV_KEYS + (WINDOWS_BASE_ENV_KEYS if nt else ())


def sanitized_env(
    extra: Mapping[str, str] | None = None,
    *,
    allow_env: Iterable[str] = (),
    allow_secrets: Iterable[str] = (),
    source: Mapping[str, str] | None = None,
    os_name: str | None = None,
) -> dict[str, str]:
    """Build the minimal environment a guarded child process receives.

    - Inherits only :func:`base_env_keys` from ``source`` (default ``os.environ``).
    - Refuses (raises :class:`EnvRefusedError`) every ``extra`` key that the
      caller has not explicitly allowed: a key must be named in ``allow_env``,
      or in ``allow_secrets`` if it looks secret (``*KEY*``, ``*TOKEN*``,
      ``*SECRET*``). Proxy variables are always refused.
    - Forces ``NO_PROXY``/``no_proxy`` to the loopback set and
      ``npm_config_offline=true``, so any ``npm install`` fails closed.
    """
    src = os.environ if source is None else source
    plain, secrets = set(allow_env), set(allow_secrets)
    refused: list[str] = []
    for key in extra or {}:
        if _is_proxy_var(key):
            refused.append(f"{key} (proxy variable)")
        elif _SECRET_RE.search(key):
            if key not in secrets:
                refused.append(f"{key} (secret-looking; not in allow_secrets)")
        elif key not in plain and key not in secrets:
            refused.append(f"{key} (not in allow_env)")
    if refused:
        raise EnvRefusedError("refused environment variables: " + ", ".join(refused))
    env = {k: src[k] for k in base_env_keys(os_name) if k in src}
    env.update(extra or {})
    env["NO_PROXY"] = LOCAL_NO_PROXY
    env["no_proxy"] = LOCAL_NO_PROXY
    env["npm_config_offline"] = "true"
    return env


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


@dataclass
class ServiceHandle:
    """A service started by :meth:`GuardedRunner.start`."""

    argv: list[str]
    target: str
    proc: subprocess.Popen[bytes]
    log: IO[bytes] | None = None

    @property
    def pid(self) -> int:
        return self.proc.pid

    def alive(self) -> bool:
        return self.proc.poll() is None

    def stop(self, timeout: float = DRAIN_TIMEOUT_S) -> None:
        """Kill the service's whole process group and reap it (idempotent)."""
        GuardedRunner._kill_group(self.proc)
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:  # pragma: no cover - SIGKILL ignored
            pass
        if self.log is not None and not self.log.closed:
            self.log.close()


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

    def check(self, target: str) -> str:
        """Scope-check ``target`` and record the decision; raise ``ScopeError`` if denied."""
        try:
            host = self.guard.check(target)
        except ScopeError as exc:
            self._record(ScopeDecision(target=target, allowed=False, reason=str(exc)))
            raise
        self._record(ScopeDecision(target=target, allowed=True, reason=f"-> {host}"))
        return host

    def run(
        self,
        argv: list[str],
        *,
        target: str,
        timeout: float = 120.0,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        allow_env: Iterable[str] = (),
        allow_secrets: Iterable[str] = (),
    ) -> ToolResult:
        """Scope-check ``target``, then run ``argv``.

        Raises :class:`ScopeError` (before spawning anything) if ``target`` is not
        on the allowlist. ``argv`` is executed with ``shell=False``. ``env`` holds
        extra variables, merged into :func:`sanitized_env`; each must be named in
        ``allow_env`` (or ``allow_secrets``), else :class:`EnvRefusedError` is
        raised before anything is spawned. A timeout is returned
        as a ``ToolResult`` with ``timed_out=True``, not raised.
        """
        # 1. Scope check FIRST: unconditional, before any process is created.
        self.check(target)

        # 2. Build the sanitised environment (refuses unlisted keys) before spawning.
        child_env = sanitized_env(env, allow_env=allow_env, allow_secrets=allow_secrets)

        # 3. Execute in a new process group.
        start = time.monotonic()
        proc = subprocess.Popen(  # noqa: S603 - argv list, shell=False, scope-checked above
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",  # tool output is untrusted bytes: never crash on non-UTF-8
            cwd=cwd,
            env=child_env,
            start_new_session=True,
        )
        timed_out = False
        try:
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._kill_group(proc)
                try:
                    stdout, stderr = proc.communicate(timeout=DRAIN_TIMEOUT_S)
                except subprocess.TimeoutExpired:
                    stdout, stderr = "", ""
                    for pipe in (proc.stdout, proc.stderr):
                        if pipe is not None:
                            pipe.close()
        finally:
            # Reap anything the child left behind in its group (e.g. a server
            # started with `&`), whether it exited normally or timed out.
            self._kill_group(proc)

        return ToolResult(
            argv=argv,
            returncode=-1 if timed_out else proc.returncode,
            stdout=self._truncate(_as_text(stdout)),
            stderr=self._truncate(_as_text(stderr)),
            duration_s=time.monotonic() - start,
            timed_out=timed_out,
        )

    def start(
        self,
        argv: list[str],
        *,
        target: str,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        allow_env: Iterable[str] = (),
        log_path: str | Path | None = None,
    ) -> ServiceHandle:
        """Scope-check ``target``, then start a long-running service (no waiting).

        The same rules as :meth:`run` apply: the scope check happens first, the
        environment is sanitised (unlisted keys refused), ``shell=False``, and the
        child runs in its own process group. Output goes to ``log_path`` (or is
        discarded). Stop it with :meth:`ServiceHandle.stop`, which kills the group.
        """
        self.check(target)
        child_env = sanitized_env(env, allow_env=allow_env)
        log = open(log_path, "ab") if log_path is not None else None  # noqa: SIM115
        try:
            proc = subprocess.Popen(  # noqa: S603 - argv list, shell=False, scope-checked
                argv,
                stdout=log if log is not None else subprocess.DEVNULL,
                stderr=subprocess.STDOUT if log is not None else subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                cwd=cwd,
                env=child_env,
                start_new_session=True,
            )
        except BaseException:
            if log is not None:
                log.close()
            raise
        return ServiceHandle(argv=argv, target=target, proc=proc, log=log)

    @staticmethod
    def _kill_group(proc: subprocess.Popen[str] | subprocess.Popen[bytes]) -> None:
        killpg = getattr(os, "killpg", None)
        try:
            if killpg is not None:
                killpg(proc.pid, signal.SIGKILL)
            else:  # Windows: no process groups via killpg
                proc.kill()
        except OSError:  # includes ProcessLookupError (group already gone)
            pass
