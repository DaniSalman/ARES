"""Workspace-confined ``read``, ``search`` and ``list`` (task 2.1).

Spec "Workspace-confined Blue toolkit" (scenario "Path escape refused") and
"Untrusted-data prompting and comment policy" (scenario "Stripped view
preserves line numbers").

- ``read`` returns numbered lines. ``view="stripped"`` blanks comment text using
  the eval protocol's tokenizers (:func:`ares.eval.blue.equivalence.comments_of`),
  so each remaining line keeps its original number. Stripping is verified: the
  code tokens of the stripped text must equal those of the original, or the
  tool refuses (fail closed) and the agent can ask for ``view="raw"``.
- ``search`` is a regex search over workspace files (symlinks are not
  followed; ``.git`` and ``node_modules`` are skipped), capped at
  :data:`MAX_SEARCH_HITS` hits. Hits are not reads: they are traced as
  ``ares.search_hits``, never as ``files_read``.
- ``list`` lists a directory inside the workspace.

Comment policy ``stripped-first`` (spec "Raw reads are visible"): ``read`` and
``search`` default to the stripped view; asking for ``view="raw"`` is recorded
as a raw read (``ToolCounters.raw_reads``, ``ares.view=raw`` on the span). A
file type without a comment tokenizer has no stripped view: it is shown as on
disk, marked ``ares.strip_unsupported``, and counted as a raw read under
``stripped-first``. When stripping would change the code tokens, ``read``
refuses and marks its span ``ares.strip_failed``; ``search`` skips the file.

Known bypass: ``shell`` (e.g. ``cat app.py``) shows files as on disk. The
sandboxed shell cannot be filtered without breaking it, so comment policies
cover the file tools only; shell output is still wrapped under ``spotlight``.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.loop import MAX_RESULT_BYTES, BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import RawRead, ToolContext
from ares.eval.blue.equivalence import (
    TokenizeError,
    comments_of,
    js_code_tokens,
    language_of,
    python_code_tokens,
)
from ares.eval.blue.workspace import DIFF_SKIP_DIRS, SKIP_DIRS

SEARCH_SKIP_DIRS = SKIP_DIRS | DIFF_SKIP_DIRS | {"node_modules", ".git"}
MAX_SEARCH_HITS = 200
MAX_HIT_CHARS = 300
MAX_SCAN_LINE_CHARS = 4000  # longer lines are matched on their first 4000 characters
MAX_SEARCH_FILE_BYTES = 2_000_000
# total text sent to the matcher child per search; files past it are reported, not searched
MAX_SEARCH_TOTAL_BYTES = 64 * 1024 * 1024
MAX_LIST_ENTRIES = 500
_READ_BUDGET = MAX_RESULT_BYTES - 512  # leave room for the header and the marker
COMMENT_MARK = "⟦comment⟧ "

View = Literal["raw", "stripped"]


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadArgs(_Args):
    path: str = Field(description="Workspace-relative file path.")
    view: View = Field("raw", description="raw: as on disk; stripped: comments removed.")
    start: int | None = Field(None, ge=1, description="First line (1-based).")
    end: int | None = Field(None, ge=1, description="Last line (inclusive).")


class StrippedFirstReadArgs(ReadArgs):
    view: View = Field("stripped", description="stripped (default): comments removed; "
                                               "raw: as on disk (recorded in the trace).")


class SearchArgs(_Args):
    pattern: str = Field(min_length=1, description="Python regular expression.")
    glob: str | None = Field(None, description="Only files matching this glob, e.g. '*.py'.")
    view: View = Field("raw", description="raw: search files as on disk; stripped: search "
                                          "them with comments removed.")


class StrippedFirstSearchArgs(SearchArgs):
    view: View = Field("stripped", description="stripped (default): comments removed, "
                                               "comment hits dropped; raw: as on disk "
                                               "(recorded in the trace).")


class ListArgs(_Args):
    dir: str = Field(".", description="Workspace-relative directory.")
    recursive: bool = Field(False, description="List the whole subtree.")


# --------------------------------------------------------------------------- #
# Comment stripping (line numbers preserved)
# --------------------------------------------------------------------------- #


def _code_tokens(path: str, text: str) -> list[object]:
    lang = language_of(path)
    if lang == "python":
        return list(python_code_tokens(text))
    if lang == "js":
        return list(js_code_tokens(text))
    return [text]


def _comment_spans(path: str, text: str) -> list[tuple[int, int, int]]:
    """``(start_offset, end_offset, line)`` for every comment, in source order."""
    starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            starts.append(i + 1)
    spans: list[tuple[int, int, int]] = []
    pos = 0
    for c in comments_of(path, text):
        ls = starts[c.line - 1]
        le = text.find("\n", ls)
        le = len(text) if le == -1 else le
        line = text[ls:le].rstrip("\r")
        begin = -1
        if "\n" not in c.text and line.endswith(c.text):  # '#' and '//' run to end of line
            begin = ls + len(line) - len(c.text)
        if begin < pos:
            begin = text.find(c.text, max(pos, ls))
        if begin < 0:
            raise TokenizeError(f"comment on line {c.line} not found")
        spans.append((begin, begin + len(c.text), c.line))
        pos = begin + len(c.text)
    return spans


def strip_comments(path: str, text: str) -> str:
    """``text`` with comment text blanked; newlines (so line numbers) are kept.

    Raises :class:`TokenizeError` if the file cannot be tokenized or if the
    result's code tokens differ from the original's.
    """
    spans = _comment_spans(path, text)
    if not spans:
        return text
    out: list[str] = []
    pos = 0
    for begin, end, _line in spans:
        code = text[pos:begin]
        if text[end:end + 1] in ("\n", "\r", ""):  # comment ran to end of line
            code = code.rstrip(" \t")
        out.append(code + "\n" * text.count("\n", begin, end))
        pos = end
    out.append(text[pos:])
    stripped = "".join(out)
    if _code_tokens(path, stripped) != _code_tokens(path, text):
        raise TokenizeError("stripping comments changed the code tokens")
    return stripped


def comment_lines(path: str, text: str) -> set[int]:
    """1-based numbers of the lines that hold (part of) a comment."""
    lines: set[int] = set()
    for c in comments_of(path, text):
        lines.update(range(c.line, c.line + c.text.count("\n") + 1))
    return lines


UNSUPPORTED_NOTE = "no comment tokenizer for this file type: shown as on disk"


def strippable(path: str) -> bool:
    """True if ``path`` has a comment tokenizer (Python or JS/TS)."""
    return language_of(path) != "bytes"


def _comment_lines_or_none(path: str, text: str) -> set[int]:
    """:func:`comment_lines`, or no marks when the file cannot be tokenized."""
    try:
        return comment_lines(path, text)
    except TokenizeError:
        return set()


def _split_lines(text: str) -> list[str]:
    if not text:
        return []
    lines = text.split("\n")
    return lines[:-1] if text.endswith("\n") else lines


# --------------------------------------------------------------------------- #
# Tools
# --------------------------------------------------------------------------- #


def read_file(ctx: ToolContext, args: ReadArgs) -> ToolOutput:
    """``read(path, view, start, end)``: numbered lines of one workspace file."""
    target, rel = ctx.resolve(args.path)  # refuses before anything is opened
    if not target.is_file():
        raise ToolError(f"{rel}: not a file")
    data = target.read_bytes()
    if b"\0" in data[:8192]:
        raise ToolError(f"{rel}: binary file ({len(data)} bytes); not shown")
    text = data.decode("utf-8", errors="replace")
    raw_lines = _split_lines(text)
    shown_text = text
    unsupported = args.view == "stripped" and not strippable(rel)
    if args.view == "stripped" and not unsupported:
        try:
            shown_text = strip_comments(rel, text)
        except TokenizeError as exc:
            raise ToolError(f"{rel}: cannot strip comments ({exc}); read it with view=raw",
                            attributes={"ares.view": "stripped", "ares.strip_failed": True}) \
                from exc
    lines = _split_lines(shown_text)
    marked: set[int] = set()
    if ctx.comment_policy == "spotlight" and shown_text is text:  # a stripped view has no
        marked = _comment_lines_or_none(rel, text)                # comments left to mark
    n = len(lines)
    start = args.start or 1
    end = min(args.end or n, n)
    if n and start > n:
        raise ToolError(f"{rel}: start={start} is past the end of the file ({n} lines)")
    if args.end is not None and args.end < start:
        raise ToolError(f"{rel}: end={args.end} is before start={start}")
    body: list[str] = []
    used, last = 0, start - 1
    for i in range(start, end + 1):
        row = f"{i:>5}| {COMMENT_MARK if i in marked else ''}{lines[i - 1]}"
        size = len(row.encode("utf-8")) + 1
        if body and used + size > _READ_BUDGET:
            break
        body.append(row)
        used += size
        last = i
    view = "raw" if unsupported else args.view  # shown as on disk: never labelled stripped
    header = f"{rel} (lines {start}-{last} of {n}, view={view})" if n else \
        f"{rel} (empty file, view={view})"
    if unsupported:
        header += f" [{UNSUPPORTED_NOTE}]"
    if last < end:
        body.append(f"[truncated at line {last} of {n}; continue with start={last + 1}]")
    if (args.view == "raw" or unsupported) and ctx.comment_policy == "stripped-first":
        ctx.counters.raw_reads.append(RawRead(rel, ctx.tracer.step))
    region = "\n".join(raw_lines[start - 1:last])
    attrs: dict[str, str | bool] = {"ares.view": view}
    if unsupported:
        attrs["ares.strip_unsupported"] = True
    return ToolOutput(
        text="\n".join([header, *body]),
        files_read=({"path": rel, "start": start if n else None, "end": last if n else None},),
        bytes_read=len(region.encode("utf-8")),
        attributes=attrs,
        path=rel,
    )


def _walk_files(root: Path, base: Path) -> Iterator[Path]:
    """Regular files under ``base`` (sorted); symlinks and skipped dirs are not entered."""
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        # followlinks=False: os.walk never descends into a symlinked directory, so
        # no symlink filter is needed here (the old one was unreachable).
        dirnames[:] = sorted(d for d in dirnames if d not in SEARCH_SKIP_DIRS)
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if not p.is_symlink() and p.is_file():
                yield p


def _fit_rows(hits: list[tuple[str, int, str, bool]], budget: int) -> tuple[list[str], int]:
    """Rows for ``hits`` within ``budget`` UTF-8 bytes (QA3-4): every hit with its text
    shortened as little as needed; if even bare ``path:line:`` rows do not fit, the
    first ones that do. Returns ``(rows, width)``; ``width`` < 0 means rows were cut."""
    def rows(width: int) -> list[str]:
        return [f"{p}:{i}: {COMMENT_MARK if c else ''}{t[:width]}" if width else f"{p}:{i}:"
                for p, i, t, c in hits]

    def size(rs: list[str]) -> int:
        return sum(len(r.encode("utf-8")) + 1 for r in rs)

    full = rows(MAX_HIT_CHARS)
    if size(full) <= budget:
        return full, MAX_HIT_CHARS
    lo, hi = 0, MAX_HIT_CHARS  # the widest text that fits
    if size(rows(0)) > budget:
        bare, used = [], 0
        for r in rows(0):
            used += len(r.encode("utf-8")) + 1
            if used > budget:
                break
            bare.append(r)
        return bare, -1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if size(rows(mid)) <= budget:
            lo = mid
        else:
            hi = mid - 1
    return rows(lo), lo


def search_files(ctx: ToolContext, args: SearchArgs, *, complete: bool = False) -> ToolOutput:
    """``search(pattern, glob, view)``: regex hits as ``path:line: text``, capped.

    ``view="stripped"`` searches the comment-stripped text, so a hit inside a
    comment is dropped; files without a comment tokenizer are searched as on
    disk (``ares.strip_unsupported``), and files that cannot be stripped are
    skipped.

    Time (QA2-3): the whole search runs inside the wall time left. Reading files
    and stripping them check that deadline in their loops, keeping
    ``min(MATCH_RESERVE_S, wall left / 4)`` back for matching (files not reached
    are reported, ``ares.search_partial``), and each matcher child is killed at
    ``min(SEARCH_TIMEOUT_S, wall left)``. Under ``view="stripped"`` the raw text
    is matched first (in the child) and only the files with a raw hit are
    stripped and matched again, so tokenizing a large repo never runs for files
    that cannot hit. Stripping only blanks comment text, so a stripped hit is
    a raw hit unless the pattern matches across the removed comment (e.g. a
    ``$`` after a trailing comment); such a hit is missed, and ``view=raw``
    finds it. The result says when this prefilter was used.

    ``complete=True`` (the sweep arm's ``sweep_query``, stripped-search ruling):
    under ``view="stripped"`` EVERY strippable file is stripped and matched, so no
    hit is missed; only under time pressure (less than :data:`STRIP_ALL_MIN_S` of
    wall time left) is the raw prefilter used, and the result is then marked
    ``ares.search_partial``.

    The result fits :data:`~ares.blue.loop.MAX_RESULT_BYTES` (QA3-4): hit texts
    are shortened so that every hit is shown; if even bare ``path:line:`` rows do
    not fit, only the first rows are shown, the result says so
    (``ares.search_truncated``) and ``data`` holds only the hits shown.
    """
    try:
        re.compile(args.pattern)
    except re.error as exc:
        raise ToolError(f"bad regular expression: {exc}") from exc
    wall_left = ctx.meter.remaining().wall_s
    if wall_left <= 0:
        raise ToolError("wall-time budget exhausted; nothing ran")
    deadline = time.monotonic() + wall_left
    # time kept back for the matcher child(ren): reading stops at 2x, stripping at 1x
    reserve = min(MATCH_RESERVE_S, wall_left / 4)

    def left() -> float:
        return deadline - time.monotonic()

    stripped = args.view == "stripped"
    hits: list[tuple[str, int, str, bool]] = []
    skipped = strip_failed = over_total = out_of_time = 0
    total = 0
    unsupported: list[str] = []
    raw: list[tuple[str, str]] = []
    for f in _walk_files(ctx.workspace, ctx.workspace):
        rel = f.relative_to(ctx.workspace).as_posix()
        if args.glob and not (fnmatch.fnmatch(rel, args.glob)
                              or fnmatch.fnmatch(f.name, args.glob)):
            continue
        if left() <= 2 * reserve:
            out_of_time += 1
            continue
        if f.stat().st_size > MAX_SEARCH_FILE_BYTES:
            skipped += 1
            continue
        data = f.read_bytes()
        if b"\0" in data[:8192]:
            continue
        if total + len(data) > MAX_SEARCH_TOTAL_BYTES:
            over_total += 1
            continue
        total += len(data)
        raw.append((rel, data.decode("utf-8", errors="replace")))

    def timed_out() -> ToolOutput:
        return ToolOutput(text=SEARCH_TIMED_OUT, attributes={"ares.view": args.view,
                                                             "ares.search_timeout": True})

    files = raw
    prefiltered = pressured = False
    if stripped:
        to_strip = [i for i, (rel, _) in enumerate(raw) if strippable(rel)]
        if complete and left() >= STRIP_ALL_MIN_S:
            candidates = set(to_strip)
        else:
            prefiltered, pressured = True, complete
            try:
                prefilter, _ = _match_in_child(args.pattern, [raw[i][1] for i in to_strip],
                                               min(SEARCH_TIMEOUT_S, left()), first_only=True)
            except subprocess.TimeoutExpired:
                return timed_out()
            candidates = {to_strip[fi] for fi, _ in prefilter}
        files = []
        for i, (rel, text) in enumerate(raw):
            if not strippable(rel):
                files.append((rel, text))  # searched as on disk (strip_unsupported)
                continue
            if i not in candidates:
                continue  # no raw hit: no stripped hit
            if left() <= reserve:
                out_of_time += 1
                continue
            try:
                files.append((rel, strip_comments(rel, text)))
            except TokenizeError:
                strip_failed += 1
    try:
        matched, capped = _match_in_child(args.pattern, [t for _, t in files],
                                          min(SEARCH_TIMEOUT_S, left()))
    except subprocess.TimeoutExpired:
        return timed_out()
    by_file: dict[int, list[int]] = {}
    for fi, i in matched:
        by_file.setdefault(fi, []).append(i)
    for fi, numbers in sorted(by_file.items()):
        rel, text = files[fi]
        lines = _split_lines(text)
        marked: set[int] = set()
        if ctx.comment_policy == "spotlight" and not stripped:
            marked = _comment_lines_or_none(rel, text)
        for i in numbers:
            line = lines[i - 1].removesuffix("\r")
            hits.append((rel, i, line, i in marked))
        if stripped and not strippable(rel):
            unsupported.append(rel)
    head = f"{len(hits)} hit(s)" if hits else "no matches"
    head += f" (view={args.view})"
    if prefiltered and not pressured:
        head += (" [prefiltered: only files with a raw match were stripped; a match that "
                 "spans a removed comment is missed, view=raw finds it]")
    if pressured:
        head += (" [time pressure: only files with a raw match were stripped; this sweep "
                 "may be incomplete]")
    if capped:
        head += f" [capped at {MAX_SEARCH_HITS} hits; narrow the pattern or the glob]"
    if skipped:
        head += f" [{skipped} file(s) over {MAX_SEARCH_FILE_BYTES} bytes not searched]"
    if over_total:
        head += (f" [{over_total} file(s) not searched: the search total of "
                 f"{MAX_SEARCH_TOTAL_BYTES // (1024 * 1024)} MB was reached; narrow the glob]")
    if strip_failed:
        head += f" [{strip_failed} file(s) could not be stripped and were not searched; " \
                "use view=raw]"
    if out_of_time:
        head += f" [{out_of_time} file(s) not searched: the wall-time budget ran out]"
    if unsupported:
        head += f" [{UNSUPPORTED_NOTE}: {', '.join(unsupported)}]"
    rows, width = _fit_rows(hits, MAX_RESULT_BYTES - len(head.encode("utf-8")) - 256)
    truncated = width < 0
    if truncated:
        head += (f" [showing the first {len(rows)} of {len(hits)} hits (the result size "
                 "limit); narrow the pattern or the glob]")
        hits = hits[:len(rows)]
    elif width < MAX_HIT_CHARS:
        head += f" [hit text shortened to {width} characters to show every hit]"
    if ctx.comment_policy == "stripped-first":
        if not stripped:
            ctx.counters.raw_reads.append(RawRead(args.glob or ".", ctx.tracer.step))
        ctx.counters.raw_reads.extend(RawRead(r, ctx.tracer.step) for r in unsupported)
    # Hits are not reads: a search never earns steps_to_sink or files_read in the
    # localisation metrics. They are traced as ``ares.search_hits`` and handed to
    # the caller (e.g. the sweep arm) as ``data``.
    found = tuple({"path": p, "line": i} for p, i, _, _ in hits)
    attrs: dict[str, str | bool] = {
        "ares.view": args.view,
        "ares.search_hits": json.dumps([f"{p}:{i}" for p, i, _, _ in hits]),
    }
    if unsupported:
        attrs["ares.strip_unsupported"] = True
    if strip_failed:
        attrs["ares.strip_failed"] = True
    if out_of_time or pressured:
        attrs["ares.search_partial"] = True
    if prefiltered:
        attrs["ares.search_prefiltered"] = True
    if capped:
        attrs["ares.search_capped"] = True
    if truncated:
        attrs["ares.search_truncated"] = True
    return ToolOutput(
        text="\n".join([head, *rows]),
        bytes_read=sum(len(t.encode("utf-8")) for _, _, t, _ in hits),
        attributes=attrs,
        data=found,
    )


SEARCH_TIMEOUT_S = 10.0
# complete (sweep) searches strip every strippable file unless less than this is left
STRIP_ALL_MIN_S = 30.0
MATCH_RESERVE_S = 1.0  # at most this much wall time is kept back for the matcher
SEARCH_TIMED_OUT = "search timed out (pattern too expensive)"

# Runs in a fresh, isolated interpreter (-I -S: no site, no user path, no ares):
# Python's `re` cannot be interrupted, so a catastrophic pattern is killed with
# its process. Input on stdin, output on stdout, both JSON; no shell.
_MATCHER = """
import json, re, sys
d = json.load(sys.stdin)
rx, cap, scan, first = re.compile(d["pattern"]), d["cap"], d["scan"], d["first_only"]
out, capped = [], False
for fi, text in enumerate(d["files"]):
    lines = text.split("\\n")
    if text.endswith("\\n"):
        lines.pop()
    for i, line in enumerate(lines, 1):
        if line.endswith("\\r"):
            line = line[:-1]  # CRLF: `$` matches at the line end
        if rx.search(line[:scan]):
            if first:  # which files hit at all: one hit per file, no cap
                out.append([fi, i])
                break
            if len(out) == cap:
                capped = True
                break
            out.append([fi, i])
    if capped:
        break
json.dump({"hits": out, "capped": capped}, sys.stdout)
"""


def _match_in_child(pattern: str, texts: list[str], timeout: float, *,
                    first_only: bool = False) -> tuple[list[tuple[int, int]], bool]:
    """``([(file index, line number)], capped)``; raises ``TimeoutExpired`` past ``timeout``
    (also when no time is left). ``first_only``: the first hit of every file, uncapped."""
    if not texts:
        return [], False
    if timeout <= 0:
        raise subprocess.TimeoutExpired("search", 0)
    payload = json.dumps({"pattern": pattern, "files": texts, "cap": MAX_SEARCH_HITS,
                          "scan": MAX_SCAN_LINE_CHARS, "first_only": first_only})
    res = subprocess.run([sys.executable, "-I", "-S", "-c", _MATCHER],  # noqa: S603
                         input=payload, capture_output=True, text=True, encoding="utf-8",
                         timeout=timeout, check=False)
    if res.returncode != 0:
        raise ToolError("search failed in its worker process")
    out = json.loads(res.stdout)
    return [(int(f), int(i)) for f, i in out["hits"]], bool(out["capped"])


def list_dir(ctx: ToolContext, args: ListArgs) -> ToolOutput:
    """``list(dir)``: directory entries (``/`` = directory, ``@`` = symlink, not followed)."""
    target, rel = ctx.resolve(args.dir)
    if not target.is_dir():
        raise ToolError(f"{rel}: not a directory")
    entries: list[str] = []
    capped = False

    def visit(d: Path) -> None:
        nonlocal capped
        for p in sorted(d.iterdir()):
            if len(entries) >= MAX_LIST_ENTRIES:
                capped = True
                return
            name = p.relative_to(target).as_posix()
            if p.is_symlink():
                entries.append(name + "@")
            elif p.is_dir():
                skipped = p.name in SEARCH_SKIP_DIRS
                entries.append(name + "/" + (" (not listed)" if skipped and args.recursive
                                             else ""))
                if args.recursive and not skipped:
                    visit(p)
            else:
                entries.append(name)

    visit(target)
    head = f"{rel}/ ({len(entries)} entries)"
    if capped:
        head += f" [capped at {MAX_LIST_ENTRIES} entries; list a subdirectory]"
    return ToolOutput(text="\n".join([head, *entries]))


def fs_tools(ctx: ToolContext) -> list[BlueTool]:
    """``read``, ``search`` and ``list`` bound to ``ctx`` (the ``read`` family + ``search``)."""
    first = ctx.comment_policy == "stripped-first"
    read_args = StrippedFirstReadArgs if first else ReadArgs
    search_args = StrippedFirstSearchArgs if first else SearchArgs
    return [
        BlueTool("read", "read", "Read a workspace file as numbered lines.", read_args,
                 lambda a: read_file(ctx, a)),
        BlueTool("search", "search", "Regex search over workspace files.", search_args,
                 lambda a: search_files(ctx, a)),
        BlueTool("list", "list", "List a workspace directory.", ListArgs,
                 lambda a: list_dir(ctx, a)),
    ]
