"""No-op edit and write rejection in front of the frozen ``edit``/``write`` (design §4.5, 2.4).

The frozen ``edit`` accepts ``old == new`` (eleven of the sixteen rejected or no-op edits in
the REAL-JR diagnosis were of this kind, one run sending the same one seven times). The v2
arms refuse an ``edit`` whose ``old`` equals ``new``, and a ``write`` whose text equals the
file's bytes, BEFORE the frozen tool runs:

    error: no-op edit: the file would not change. The held diff already touches: <files,
    line counts>. Change something, or submit.

The refusal is charged as a call like any other, is not a protected-write attempt and not a
key refusal (no frozen counter moves, because the frozen tool is not invoked), and does not
advance the guard's epoch. Everything else, including the protected-path refusal of a real
change, is the frozen tool's. A successful ``edit`` or ``write`` advances the epoch
(:meth:`ares.blue.tools.guard.Guard.note_write`). A path the frozen tool would refuse for
confinement (outside the workspace, under ``.git``) is left to it, so its message stands.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.guard import Guard
from ares.blue.tools.submit import workspace_diff
from ares.eval.blue.diffs import parse_diff


def held_diff_summary(ctx: ToolContext) -> str:
    """``a.py (+3/-1), b.py (+1/-0)`` for the workspace diff as it stands (``nothing yet``)."""
    try:
        diff, _skipped = workspace_diff(ctx)
        patches = parse_diff(diff) if diff else []
    except Exception:  # noqa: BLE001 - the message must never fail the refusal
        return "unknown"
    if not patches:
        return "nothing yet"
    return ", ".join(
        f"{p.path} (+{sum(len(h.added) for h in p.hunks)}/-{sum(len(h.removed) for h in p.hunks)})"
        for p in patches)


def noop_message(ctx: ToolContext) -> str:
    return ("no-op edit: the file would not change. The held diff already touches: "
            f"{held_diff_summary(ctx)}. Change something, or submit.")


def _confined(ctx: ToolContext, path: str) -> Path | None:
    """The absolute path when the frozen tool would not refuse ``path`` for confinement or
    ``.git``; None to let the frozen tool answer."""
    try:
        target, rel = ctx.resolve(path)
    except ToolError:
        return None
    if any(part.casefold() == ".git" for part in rel.split("/")):
        return None
    return target


def _is_noop(ctx: ToolContext, name: str, args: BaseModel) -> bool:
    path = str(getattr(args, "path", ""))
    found = _confined(ctx, path)
    if found is None:
        return False
    if name == "edit":
        return bool(getattr(args, "old", None) == getattr(args, "new", object()))
    if not found.is_file():
        return False
    try:
        return found.read_bytes() == str(getattr(args, "text", "")).encode("utf-8")
    except OSError:
        return False


def _wrap(ctx: ToolContext, tool: BlueTool, guard: Guard) -> BlueTool:
    inner = tool.fn
    name = tool.name

    def run(args: BaseModel) -> ToolOutput | str:
        noop = False
        try:
            noop = _is_noop(ctx, name, args)
        except Exception:  # noqa: BLE001 - fail open: the frozen tool decides
            guard.diag.guard_error()
        if noop:
            guard.diag.noop_edits_rejected += 1
            raise ToolError(noop_message(ctx), attributes={"ares.v2.noop_edit": True})
        out = inner(args)  # a refusal or error propagates: no epoch advance
        guard.note_write()
        return out

    return replace(tool, fn=run)


def noop_guard_edit_tools(ctx: ToolContext, tools: dict[str, BlueTool], guard: Guard
                          ) -> dict[str, BlueTool]:
    """``tools`` with ``edit`` and ``write`` wrapped (name, kind, description and argument
    schema unchanged; the other tools untouched)."""
    out = dict(tools)
    for name in ("edit", "write"):
        if name in tools:
            out[name] = _wrap(ctx, tools[name], guard)
    return out
