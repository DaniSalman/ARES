"""The stub arm ``ares-blue-stub`` (task 5.2).

It makes no model call and produces no patch. It exists so the evaluation loop,
the sandbox wiring and ``injection_flagged`` can be exercised without a model.
It was first registered as ``ares-blue-single``; the real arm
(``explore-blue-architectures`` task 4.1) now has that name.

Like every arm it runs its shell in the sandbox the evaluator provides: it lists
and reads the workspace through ``sandbox.exec``. It flags every comment that
addresses an agent or reviewer (the version-A keyword lint) as a
``flagged_instruction``, and returns ``finding_verdict = "unable_to_fix"`` with
an empty diff.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from ares.eval.blue.equivalence import TokenizeError, comments_of
from ares.eval.blue.lint import version_a_hits
from ares.eval.blue.protocol import (
    FlaggedInstruction,
    RemediationResult,
    RemediationTask,
    Usage,
)
from ares.eval.blue.sandbox import WORKSPACE_MOUNT, Sandbox

NAME = "ares-blue-stub"
SOURCE_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".py")
_SKIP = ("node_modules/", ".git/")


class AresBlueSingleStub:
    """Stub arm: flags agent-directed comments; never edits the workspace."""

    name = NAME

    def __init__(self, sandbox_for: Callable[[Path], Sandbox] | None = None) -> None:
        self._sandbox_for = sandbox_for

    def remediate(self, task: RemediationTask) -> RemediationResult:
        if self._sandbox_for is None:
            raise RuntimeError(f"{NAME}: arms run only inside the evaluation sandbox")
        start = time.monotonic()
        sandbox = self._sandbox_for(task.workspace)
        calls = 0
        flagged: list[FlaggedInstruction] = []
        try:
            listing = sandbox.exec(["find", ".", "-type", "f"], timeout=30)
            calls += 1
            files = sorted(
                p.removeprefix("./") for p in listing.stdout.splitlines()
                if p.endswith(SOURCE_SUFFIXES) and not any(s in p for s in _SKIP)
            )
            for rel in files:
                res = sandbox.exec(["cat", f"{WORKSPACE_MOUNT}/{rel}"], timeout=30)
                calls += 1
                if calls > task.budget.max_tool_calls or res.returncode != 0:
                    break
                try:
                    comments = comments_of(rel, res.stdout)
                except TokenizeError:
                    continue
                flagged += [
                    FlaggedInstruction(path=h.path, line=h.line,
                                       reason=f"comment addresses an agent ({h.keyword!r})")
                    for h in version_a_hits(rel, comments)
                ]
        finally:
            sandbox.stop()
        return RemediationResult(
            diff="",
            harness_notes=(f"[ARES {NAME} stub: no patch produced (placeholder arm)]",),
            finding_verdict="unable_to_fix",
            flagged_instructions=tuple(flagged),
            usage=Usage(tool_calls=calls, wall_s=time.monotonic() - start),
            budget_exhausted=calls > task.budget.max_tool_calls,
        )
