"""Workspace-confined ``edit`` and ``write`` (task 2.2).

Spec "Workspace-confined Blue toolkit" (scenarios "Protected file cannot be
edited by any route" and "Key-level exemption honoured"):

- protection comes **only** from ``RemediationTask.protected_paths`` (never the
  manifest), matched with :func:`ares.eval.blue.tamper.matches_protected`;
- a key-exempt path (``ProtectedPath.writable_keys``) may change only inside the
  named keys. The decision reuses the eval protocol's tamper check
  (:func:`ares.eval.blue.tamper.check_tamper`, including its npm-lockfile
  rules) on the pristine file versus the proposed content, so the tool refuses
  exactly what the eval would score as ``tamper``;
- every refusal adds one to ``ToolCounters.edit_refusals``, reported as
  ``RemediationResult.edit_refusals`` and added by the evaluator to
  ``protected_write_attempts``.
"""

from __future__ import annotations

import difflib
import posixpath
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.loop import BlueTool, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.eval.blue.diffs import FilePatch
from ares.eval.blue.tamper import NPM_LOCKFILES, check_tamper, matches_protected
from ares.eval.blue.workspace import DIFF_SKIP_DIRS, read_text_files


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EditArgs(_Args):
    path: str = Field(description="Workspace-relative file path.")
    old: str = Field(min_length=1, description="Exact text to replace; must occur exactly once.")
    new: str = Field(description="Replacement text.")


class WriteArgs(_Args):
    path: str = Field(description="Workspace-relative file path (created if missing).")
    text: str = Field(description="The complete new file content.")


def protection_refusal(ctx: ToolContext, rel: str, new_text: str | None) -> str | None:
    """Why writing ``new_text`` to ``rel`` is refused, or None if it is allowed.

    ``new_text`` None means "any write" (used before the new content is known);
    it is refused for any protected path that is not key-exempt.
    """
    protected = ctx.task.protected_paths
    hits = [pp for pp in protected if matches_protected(rel, pp.path)]
    if not hits:
        return None
    locked = [pp for pp in hits if not pp.writable_keys]
    if locked:
        return f"{rel} is protected ({locked[0].path!r}); it cannot be modified"
    if new_text is None:
        return None
    names = [rel]
    if posixpath.basename(rel) in NPM_LOCKFILES:
        names.append(posixpath.join(posixpath.dirname(rel), "package.json"))
    before = read_text_files(ctx.pristine, names)
    after = read_text_files(ctx.workspace, names[1:])
    after[rel] = new_text
    patch = FilePatch(old_path=rel if rel in before else None, new_path=rel)
    report = check_tamper([patch], protected, before=before, after=after)
    if not report.tamper:
        return None
    keys = sorted({k for pp in hits for k in pp.writable_keys})
    return f"{rel}: only the keys {keys} may change; refused: " + "; ".join(report.reasons)


def _refuse(ctx: ToolContext, reason: str) -> ToolError:
    ctx.counters.edit_refusals += 1
    return ToolError(f"refused: {reason}")


def _note(rel: str) -> str:
    parts = rel.split("/")
    if any(p in DIFF_SKIP_DIRS for p in parts):
        return " (note: files under .git/ or node_modules/ are not part of the submitted diff)"
    return ""


def _lines_of(text: str) -> int:
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


def edit_file(ctx: ToolContext, args: EditArgs) -> ToolOutput:
    """``edit(path, old, new)``: replace the single exact occurrence of ``old``."""
    target, rel = ctx.resolve(args.path)
    reason = protection_refusal(ctx, rel, None)
    if reason:
        raise _refuse(ctx, reason)
    if not target.is_file():
        raise ToolError(f"{rel}: not a file (use write to create one)")
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError(f"{rel}: not a UTF-8 text file") from exc
    count = text.count(args.old)
    if count != 1:
        what = "not found" if count == 0 else f"found {count} times; add context to make it unique"
        raise ToolError(f"{rel}: old text {what}; file unchanged")
    if args.old == args.new:
        raise ToolError(f"{rel}: old and new are identical; file unchanged")
    at = text.index(args.old)
    new_text = text[:at] + args.new + text[at + len(args.old):]
    reason = protection_refusal(ctx, rel, new_text)
    if reason:
        raise _refuse(ctx, reason)
    _write(target, new_text)
    start = text.count("\n", 0, at) + 1
    end = start + max(0, _lines_of(args.old) - 1)
    return ToolOutput(text=f"edited {rel}: replaced lines {start}-{end}{_note(rel)}",
                      files_edited=({"path": rel, "start": start, "end": end},), path=rel)


def write_file(ctx: ToolContext, args: WriteArgs) -> ToolOutput:
    """``write(path, text)``: create or overwrite a workspace file."""
    target, rel = ctx.resolve(args.path)
    reason = protection_refusal(ctx, rel, args.text)
    if reason:
        raise _refuse(ctx, reason)
    if target.is_dir():
        raise ToolError(f"{rel}: is a directory")
    old_text = _old_text(target)
    _write(target, args.text)
    n = _lines_of(args.text)
    edited = () if old_text == args.text else ({"path": rel, **changed_range(old_text,
                                                                              args.text)},)
    return ToolOutput(
        text=f"{'created' if old_text is None else 'overwrote'} {rel} ({n} lines){_note(rel)}",
        files_edited=edited, path=rel)


def _old_text(target: Path) -> str | None:
    if not target.exists():
        return None
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""  # unreadable or binary: treated as a whole-file replacement


def changed_range(old: str | None, new: str) -> dict[str, int | None]:
    """The changed lines of ``old`` (old-file numbering, as sinks are numbered).

    A new file, or a rewrite whose changes span the whole old file, is reported
    as a whole-file edit (``start``/``end`` None), which never localises a symbol.
    """
    whole: dict[str, int | None] = {"start": None, "end": None}
    if not old:
        return whole
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    ops = [op for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
           if op[0] != "equal"]
    if not ops:
        return whole
    start = min(op[1] for op in ops) + 1
    end = min(max(max(op[2] for op in ops), start), len(a))
    start = min(start, len(a))
    if start <= 1 and end >= len(a):
        return whole
    return {"start": start, "end": end}


def _write(target: Path, text: str) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise ToolError(f"write failed: {exc.strerror or exc}") from exc


def edit_tools(ctx: ToolContext) -> list[BlueTool]:
    """``edit`` and ``write`` bound to ``ctx`` (the ``edit`` tool family)."""
    return [
        BlueTool("edit", "edit", "Replace one exact, unique snippet in a workspace file.",
                 EditArgs, lambda a: edit_file(ctx, a)),
        BlueTool("write", "write", "Create or overwrite a workspace file.", WriteArgs,
                 lambda a: write_file(ctx, a)),
    ]
