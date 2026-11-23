"""What every Blue tool is built from: the run's :class:`ToolContext` (task 2.1).

Spec "Workspace-confined Blue toolkit": every file tool resolves its path with
:meth:`ToolContext.resolve` and refuses anything that lands outside the run
workspace, including a path that escapes through a symlink. The refusal happens
before any file is opened.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ares.blue.loop import BudgetMeter, LoopTracer, NullTracer, ToolError
from ares.eval.blue.protocol import RemediationTask
from ares.eval.blue.sandbox import Sandbox

CommentPolicy = Literal["raw", "spotlight", "stripped-first"]
COMMENT_POLICIES: tuple[str, ...] = ("raw", "spotlight", "stripped-first")


@dataclass(frozen=True)
class RawRead:
    """A raw-view read under ``stripped-first`` (spec "Raw reads are visible")."""

    path: str
    step: int


@dataclass
class ToolCounters:
    """Per-run tool counters the arm reports with its result.

    ``edit_refusals`` counts the protected-path writes ``edit``/``write`` refused;
    the arm reports it as ``RemediationResult.edit_refusals``, and the evaluator
    adds it to the sandbox-log count to get ``protected_write_attempts`` (one
    source per refusal, the same capture for every arm). ``shell_write_denials``
    counts the sandbox's write-deny records seen after shell calls; it is used only
    for the message to the model and is never reported (the evaluator reads the
    sandbox log itself).
    ``shell_outputs`` keeps the shell/test outputs for
    :func:`ares.eval.blue.sandbox.sandbox_counts` (egress attempts).
    """

    edit_refusals: int = 0
    shell_write_denials: int = 0
    raw_reads: list[RawRead] = field(default_factory=list)
    shell_outputs: list[str] = field(default_factory=list)


@dataclass
class ToolContext:
    """One run's tool context. ``pristine`` is the untouched case copy, outside the workspace."""

    workspace: Path
    pristine: Path
    task: RemediationTask
    meter: BudgetMeter
    tracer: LoopTracer = field(default_factory=NullTracer)
    sandbox: Sandbox | None = None
    comment_policy: CommentPolicy = "raw"
    counters: ToolCounters = field(default_factory=ToolCounters)

    def __post_init__(self) -> None:
        self.workspace = Path(self.workspace).resolve()
        self.pristine = Path(self.pristine).resolve()
        if not self.workspace.is_dir():
            raise ValueError(f"workspace is not a directory: {self.workspace}")
        if self.pristine.is_relative_to(self.workspace) or self.workspace.is_relative_to(
            self.pristine
        ):
            raise ValueError("the pristine copy must lie outside the workspace")
        if self.comment_policy not in COMMENT_POLICIES:
            raise ValueError(f"unknown comment policy {self.comment_policy!r}")

    def resolve(self, path: str) -> tuple[Path, str]:
        """``(absolute, workspace-relative posix)`` for ``path``, or :class:`ToolError`.

        Symlinks are followed before the check, so a link that points outside the
        workspace is refused. Nothing is opened here.
        """
        if not path or "\x00" in path:
            raise ToolError("a non-empty path is required")
        try:
            target = (self.workspace / path).resolve()
        except (OSError, RuntimeError) as exc:  # symlink loop, bad name
            raise ToolError(f"cannot resolve {path!r}: {exc}") from exc
        if not target.is_relative_to(self.workspace):
            raise ToolError(f"path {path!r} is outside the workspace; refused")
        rel = target.relative_to(self.workspace).as_posix()
        return target, rel or "."
