"""``read_many``: up to eight file excerpts in one tool call (design §5.1, task 3.1).

Each item has exactly the frozen ``read`` semantics for its ``view``, the comment policy
(``spotlight`` markers, the ``stripped-first`` default view and the recording of raw reads,
per item) and path resolution (``ToolContext.resolve``): the item is read by the frozen
:func:`ares.blue.tools.fs.read_file`, not reimplemented. The 16 KiB result cap is shared: the
budget is split over the items (a short item donates its slack) and every item that is cut
says so, with the line to continue from. A bad item (missing, a directory, outside the
workspace, binary) yields an inline error for that item only; the call fails only when every
item fails. A protected file stays readable, as for ``read``. One tool call is charged.

This answers the seven to eleven chunked post-sink reads of the REAL-JR diagnosis: one call
returns the sink file's two ranges plus its test and caller file.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.loop import MAX_RESULT_BYTES, BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.fs import ReadArgs, StrippedFirstReadArgs, View, read_file
from ares.blue.tools.v2_diag import V2Diagnostics

MAX_ITEMS = 8
_FRAME_BYTES = 1024  # room kept for the call header and the item separators
_ROW = re.compile(r"^\s*(\d+)\| ")
_FROZEN_CUT = re.compile(r"^\[truncated at line (\d+) of (\d+); continue with start=\d+\]$")


class ReadItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="Workspace-relative file path.")
    start: int | None = Field(None, ge=1, description="First line (1-based).")
    end: int | None = Field(None, ge=1, description="Last line (inclusive).")
    view: View | None = Field(None, description="raw or stripped; default: the comment "
                                                "policy's own default (as for read).")


class ReadManyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requests: list[ReadItem] = Field(
        min_length=1, max_length=MAX_ITEMS,
        description="1 to 8 items {path, start?, end?, view?}, each read like `read`.")


def _fit(text: str, index: int, share: int) -> str:
    """``text`` (one item's frozen ``read`` result) within ``share`` bytes: the header and as
    many numbered rows as fit, then a marker naming the line to continue from."""
    if len(text.encode("utf-8")) <= share:
        return text.replace("\n[truncated at", f"\n[item {index} truncated at").replace(
            "; continue with start=", "; request start=") if "[truncated at" in text else text
    lines = text.split("\n")
    header, rows = lines[0], [ln for ln in lines[1:] if _ROW.match(ln)]
    total = 0
    for ln in reversed(lines):
        cut = _FROZEN_CUT.match(ln)
        if cut:
            total = int(cut.group(2))
            break
    if not total and rows:
        total = int(_ROW.match(rows[-1]).group(1))  # type: ignore[union-attr]
    kept: list[str] = []
    used = len(header.encode("utf-8")) + 120  # the closing marker
    for row in rows:
        size = len(row.encode("utf-8")) + 1
        if kept and used + size > share:
            break
        kept.append(row)
        used += size
    last = int(_ROW.match(kept[-1]).group(1)) if kept else 0  # type: ignore[union-attr]
    marker = f"[item {index} truncated at line {last} of {total}; request start={last + 1}]"
    return "\n".join([header, *kept, marker])


def read_many(ctx: ToolContext, args: ReadManyArgs, *, max_items: int = MAX_ITEMS,
              diag: V2Diagnostics | None = None) -> ToolOutput:
    """``read_many(requests)``: the items read like ``read``, one result."""
    if len(args.requests) > max_items:
        raise ToolError(f"refused: read_many takes at most {max_items} items, got "
                        f"{len(args.requests)}; split the request")
    arg_cls = StrippedFirstReadArgs if ctx.comment_policy == "stripped-first" else ReadArgs
    results: list[ToolOutput | str] = []
    for item in args.requests:
        fields = {k: v for k, v in item.model_dump().items() if v is not None}
        try:
            results.append(read_file(ctx, arg_cls.model_validate(fields)))
        except ToolError as exc:
            results.append(f"error: {exc}")
        except Exception as exc:  # noqa: BLE001 - one unreadable item never fails the others
            results.append(f"error: {item.path}: cannot read: {type(exc).__name__}")
    ok = [r for r in results if isinstance(r, ToolOutput)]
    if not ok:
        raise ToolError("read_many: every item failed: " + "; ".join(
            f"[item {i}] {r}" for i, r in enumerate(results, 1) if isinstance(r, str)))
    # share the cap: the short items donate their slack to the long ones
    room = MAX_RESULT_BYTES - _FRAME_BYTES - 64 * len(results)
    sizes = [len(r.text.encode("utf-8")) if isinstance(r, ToolOutput) else len(r.encode("utf-8"))
             for r in results]
    shares = _shares(sizes, room)
    parts: list[str] = [f"read_many: {len(ok)} of {len(results)} item(s) read"]
    for i, (res, share) in enumerate(zip(results, shares, strict=True), 1):
        body = _fit(res.text, i, share) if isinstance(res, ToolOutput) else res
        parts.append(f"--- item {i} ---\n{body}")
    if diag is not None:
        diag.read_many(len(args.requests))
    return ToolOutput(
        text="\n".join(parts),
        files_read=tuple(f for r in ok for f in r.files_read),
        bytes_read=sum(r.bytes_read for r in ok),
        attributes={"ares.v2.read_many_items": len(args.requests),
                    "ares.v2.read_many_ok": len(ok)})


def _shares(sizes: list[int], room: int) -> list[int]:
    """A fair split of ``room`` over items of ``sizes``: an item that needs less than an even
    share keeps its size and the slack goes to the others."""
    shares = [0] * len(sizes)
    left = room
    pending = sorted(range(len(sizes)), key=lambda i: sizes[i])
    while pending:
        even = left // len(pending)
        i = pending.pop(0)
        shares[i] = min(sizes[i], even)
        left -= shares[i]
    return shares


def read_many_tool(ctx: ToolContext, *, max_items: int = MAX_ITEMS,
                   diag: V2Diagnostics | None = None) -> BlueTool:
    """``read_many`` bound to ``ctx`` (the arm adds it to the toolkit)."""
    fn: Callable[[ReadManyArgs], ToolOutput] = lambda a: read_many(  # noqa: E731
        ctx, a, max_items=max_items, diag=diag)
    return BlueTool(
        "read_many", "read",
        f"Read up to {max_items} file excerpts in ONE call: requests=[{{path, start?, end?, "
        "view?}}, ...], each exactly like `read`. Use it to see a sink, its caller and its "
        "test together instead of several single reads.",
        ReadManyArgs, fn)  # type: ignore[arg-type]
