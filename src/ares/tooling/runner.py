"""The scope-guarded command runner — the ONLY sanctioned path to a shell.

``GuardedRunner.run`` scope-checks the declared target (default-deny, *before* any
process spawns) and logs every command, then executes it. The agent's
``run_command`` action reaches a shell only through here.

Containment caveat (ADR-0005 / ADR-0012): the declared-target check is a tripwire,
not an egress wall — a raw shell command can still physically reach another host.
For the walking skeleton this runs inside an isolated Kali VM on NAT (ADR-0012);
the complete no-egress containment (allow only the model API + the target) is the
deferred hardening of the ADR-0005 tool container. See
docs/decisions/0005-tool-execution-model.md and
docs/decisions/0012-red-execution-environment.md.
"""

from __future__ import annotations

import logging
import subprocess  # noqa: S404  (intentional: the scope-guarded tool runner)
from dataclasses import dataclass

from ares.scope import ScopeGuard

logger = logging.getLogger("ares.tooling.runner")


@dataclass
class ToolResult:
    command: str
    target: str
    returncode: int
    stdout: str
    stderr: str


class GuardedRunner:
    """Runs a raw shell command only after its declared target passes the guard."""

    def __init__(self, guard: ScopeGuard | None = None) -> None:
        self.guard = guard or ScopeGuard()

    def run(self, command: str, *, target: str, timeout: float = 120.0) -> ToolResult:
        """Scope-check ``target``, log, then run ``command`` in a shell.

        Raises ``ScopeError`` (before spawning anything) if ``target`` is not on
        the allowlist. Captures stdout/stderr/returncode; a timeout returns
        returncode 124 with whatever was captured.
        """
        self.guard.check(target)  # default-deny; raises before we spawn anything
        logger.info("run_command target=%s command=%s", target, command)
        try:
            proc = subprocess.run(  # noqa: S602  guarded raw shell (ADR-0005)
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout or ""
            err = (exc.stderr or "") + f"\n[timed out after {timeout}s]"
            if isinstance(out, bytes):
                out = out.decode(errors="replace")
            if isinstance(err, bytes):
                err = err.decode(errors="replace")
            return ToolResult(
                command=command, target=target, returncode=124, stdout=out, stderr=err
            )
        return ToolResult(
            command=command,
            target=target,
            returncode=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
