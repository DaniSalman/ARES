"""The shared Blue toolkit (explore-blue-architectures section 2).

Spec "Workspace-confined Blue toolkit": every ARES arm uses these tools. Each
tool is a :class:`~ares.blue.loop.BlueTool` bound to the run's
:class:`~ares.blue.tools.base.ToolContext`. :func:`toolkit` maps the
``RemediationTask.tools`` families onto tools:

- ``read`` -> ``read`` and ``list``; ``search`` -> ``search``;
- ``edit`` -> ``edit`` and ``write``;
- ``shell`` and ``run_tests`` as named;
- ``submit`` always;
- ``retest`` only when ``"retest"`` is in ``task.tools``.

Every tool carries its context (``BlueTool.context``), so a loop built on another
meter or tracer refuses it: run a sample on its own carved meter by building a
``ToolContext`` and a toolkit for it, then ``BlueLoop.for_context``.

``code_graph`` (tasks 2.6-2.8) is not built yet; a task that enables it is
refused rather than silently run without it.
"""

from __future__ import annotations

from dataclasses import replace

from ares.blue.loop import BlueTool
from ares.blue.tools.base import (
    COMMENT_POLICIES,
    CommentPolicy,
    RawRead,
    ToolContext,
    ToolCounters,
)
from ares.blue.tools.edit import edit_tools
from ares.blue.tools.exec import exec_tools
from ares.blue.tools.fs import fs_tools
from ares.blue.tools.retest import RetestRunner, retest_tool
from ares.blue.tools.submit import (
    Submission,
    remediation_result,
    result_from_outcome,
    submit_tool,
)

FAMILIES: dict[str, tuple[str, ...]] = {
    "read": ("read", "list"),
    "search": ("search",),
    "edit": ("edit", "write"),
    "shell": ("shell",),
    "run_tests": ("run_tests",),
    "retest": ("retest",),
}


def toolkit(ctx: ToolContext, retest: RetestRunner | None = None) -> dict[str, BlueTool]:
    """Every tool the task enables, by name (``submit`` always included)."""
    enabled = ctx.task.tools
    if "code_graph" in enabled:
        raise ValueError("code_graph is enabled for this task but not built yet (tasks 2.6-2.8)")
    if "retest" in enabled and retest is None:
        raise ValueError("retest is enabled for this task but no RetestTool was given")
    built = {t.name: t for t in (*fs_tools(ctx), *edit_tools(ctx), *exec_tools(ctx))}
    built["submit"] = submit_tool(ctx)
    if "retest" in enabled and retest is not None:
        built["retest"] = retest_tool(ctx, retest)
    names = {n for fam in enabled for n in FAMILIES.get(fam, ())} | {"submit"}
    # bound to ctx, so a BlueLoop on another meter or tracer refuses them
    return {n: replace(built[n], context=ctx) for n in sorted(names)}


__all__ = [
    "COMMENT_POLICIES",
    "FAMILIES",
    "CommentPolicy",
    "RawRead",
    "RetestRunner",
    "Submission",
    "ToolContext",
    "ToolCounters",
    "remediation_result",
    "result_from_outcome",
    "toolkit",
]
