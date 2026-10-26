"""The scope-guarded subprocess runner.

Skeleton for Iteration 1. The contract it must uphold: resolve the target host,
pass it through the scope guard, and refuse (raise ``ScopeError``) before any
process is spawned if the host is out of scope. Tool wrappers build their argv
and hand it here with the target they intend to hit.
"""

from __future__ import annotations

from dataclasses import dataclass

from ares.scope import ScopeGuard


@dataclass
class ToolResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str


class GuardedRunner:
    """Runs external tools only after the target passes the scope guard."""

    def __init__(self, guard: ScopeGuard | None = None) -> None:
        self.guard = guard or ScopeGuard()

    def run(self, argv: list[str], *, target: str, timeout: float = 120.0) -> ToolResult:
        """Scope-check ``target``, then run ``argv``.

        Raises ``ScopeError`` (before spawning anything) if ``target`` is not on
        the allowlist. Implementation of the actual subprocess call lands in
        Iteration 1 (task: tooling/runner) — kept unimplemented here so no
        unscoped execution path exists yet.
        """
        self.guard.check(target)  # default-deny; raises before we go further
        raise NotImplementedError(
            "GuardedRunner.run is implemented in Iteration 1 (see backlog: "
            "'Scope-guarded tool runner'). The scope check above is already active."
        )
