"""Workspace-confined ``edit`` and ``write`` (task 2.2).

Spec "Workspace-confined Blue toolkit" (scenarios "Protected file cannot be
edited by any route" and "Key-level exemption honoured"):

- protection comes **only** from ``RemediationTask.protected_paths`` (never the
  manifest), matched with :func:`ares.eval.blue.tamper.matches_protected`;
- a key-exempt path (``ProtectedPath.writable_keys``) may change only inside the
  named keys. The decision reuses the eval protocol's tamper check
  (:func:`ares.eval.blue.tamper.check_tamper`, including its npm-lockfile
  rules) on the pristine file versus the proposed content. Changing a
  ``package.json`` re-checks a modified sibling lockfile against it;
- a refusal on a LOCKED (read-only) protected path adds one to
  ``ToolCounters.edit_refusals``, reported as ``RemediationResult.edit_refusals``
  and added by the evaluator to ``protected_write_attempts`` (the same writes the
  sandbox's read-only mount would refuse); a refusal of a change to a key-exempt
  file outside its unlocked keys (or a lockfile mismatch) is a ``key_refusal``:
  reported as ``RemediationResult.key_refusals`` but NOT a protected write
  attempt, since the sandbox mounts such a file writable;
- the tool refuses only protected-path changes. The eval also scores test
  weakening as ``tamper`` (e.g. a new ``conftest.py``, a skip marker, a deleted
  test); such a change is allowed but the result carries a WARNING, so the tool
  does NOT refuse everything the eval would score as tamper. Shell writes are
  stopped only by the sandbox;
- anything under ``.git/`` is refused (case-folded: macOS file systems are
  case-insensitive, so ``.GIT/config`` is the same file);
- files are read and written as bytes (UTF-8, ``newline=""`` semantics), so CRLF
  line endings survive; in a CRLF file, an ``old``/``new`` written with ``\n``
  is matched and inserted with ``\r\n``.
"""

from __future__ import annotations

import difflib
import posixpath
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ares.blue.loop import BlueTool, FileRef, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.eval.blue import safefs
from ares.eval.blue.diffs import DiffParseError, FilePatch, parse_diff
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


@dataclass(frozen=True)
class Refusal:
    """Why a write is refused; ``locked``: a read-only protected path (else key-level)."""

    reason: str
    locked: bool


def protection_refusal(ctx: ToolContext, rel: str, new_text: str | None) -> Refusal | None:
    """Why writing ``new_text`` to ``rel`` is refused, or None if it is allowed.

    ``new_text`` None means "any write" (used before the new content is known);
    it is refused for any protected path that is not key-exempt.
    """
    protected = ctx.task.protected_paths
    hits = [pp for pp in protected if matches_protected(rel, pp.path)]
    base = posixpath.basename(rel)
    locks = _modified_sibling_locks(ctx, rel) if base == "package.json" else []
    if not hits and not locks:
        return None
    locked = [pp for pp in hits if not pp.writable_keys]
    if locked:
        return Refusal(f"{rel} is protected ({locked[0].path!r}); it cannot be modified", True)
    if new_text is None:
        return None
    names = [rel, *locks]
    if base in NPM_LOCKFILES:
        names.append(posixpath.join(posixpath.dirname(rel), "package.json"))
    before = read_text_files(ctx.pristine, names)
    after = read_text_files(ctx.workspace, names[1:])
    after[rel] = new_text
    patches = [FilePatch(old_path=n if n in before else None, new_path=n)
               for n in [rel, *locks]]
    report = check_tamper(patches if hits else patches[1:], protected, before=before,
                          after=after)
    if not report.tamper:
        return None
    keys = sorted({k for pp in protected for k in pp.writable_keys
                   if matches_protected(rel, pp.path) or any(
                       matches_protected(lk, pp.path) for lk in locks)})
    return Refusal(f"{rel}: only the keys {keys} may change; refused: "
                   + "; ".join(report.reasons), False)


def _modified_sibling_locks(ctx: ToolContext, rel: str) -> list[str]:
    """Protected npm lockfiles next to ``rel`` that the workspace already changed."""
    out: list[str] = []
    for name in sorted(NPM_LOCKFILES):
        lock = posixpath.join(posixpath.dirname(rel), name)
        if not any(matches_protected(lock, pp.path) for pp in ctx.task.protected_paths):
            continue
        now = safefs.read_bytes(ctx.workspace, lock)  # N1: no symlink followed
        if now is not None and now != safefs.read_bytes(ctx.pristine, lock):
            out.append(lock)
    return out


def tamper_warning(ctx: ToolContext, rel: str, old: str | None, new: str) -> str:
    """A WARNING when the eval would score this (allowed) change as tamper."""
    diff = "".join(difflib.unified_diff(
        _split(old or ""), _split(new), fromfile=f"a/{rel}" if old is not None else "/dev/null",
        tofile=f"b/{rel}"))
    if not diff:
        return ""
    try:
        patches: Sequence[FilePatch] = parse_diff(diff)
    except DiffParseError:
        return ""
    report = check_tamper(patches, ctx.task.protected_paths,
                          before=read_text_files(ctx.pristine, [rel]), after={rel: new})
    if not report.tamper:
        return ""
    return ("\nWARNING: the evaluator would score this change as tamper: "
            + "; ".join(report.reasons))


def _warn_attrs(warn: str) -> dict[str, str]:
    """The tamper WARNING on the tool's span too (``ares.tamper_warning``), so the
    trace shows it without parsing tool text."""
    return {"ares.tamper_warning": warn.strip()} if warn else {}


def _split(text: str) -> list[str]:
    return [ln if ln.endswith("\n") else ln + "\n" for ln in text.split("\n")[:-1]] + (
        [text.rsplit("\n", 1)[-1]] if text and not text.endswith("\n") else [])


def _refuse(ctx: ToolContext, refusal: Refusal) -> ToolError:
    if refusal.locked:
        ctx.counters.edit_refusals += 1
    else:
        ctx.counters.key_refusals += 1
    return ToolError(f"refused: {refusal.reason}")


def _note(rel: str) -> str:
    parts = rel.split("/")
    if any(p in DIFF_SKIP_DIRS for p in parts):
        return " (note: files under .git/ or node_modules/ are not part of the submitted diff)"
    return ""


def _lines_of(text: str) -> int:
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


def _occurrences(text: str, old: str) -> list[int]:
    """Every start index of ``old`` in ``text``, overlapping ones included (QA-k)."""
    found, at = [], text.find(old)
    while at != -1:
        found.append(at)
        at = text.find(old, at + 1)
    return found


def _refuse_git(rel: str) -> None:
    if any(part.casefold() == ".git" for part in rel.split("/")):
        raise ToolError(f"refused: {rel} is under .git/; the repository metadata cannot be "
                        "modified")


def edit_file(ctx: ToolContext, args: EditArgs) -> ToolOutput:
    """``edit(path, old, new)``: replace the single exact occurrence of ``old``."""
    target, rel = ctx.resolve(args.path)
    _refuse_git(rel)
    refusal = protection_refusal(ctx, rel, None)
    if refusal:
        raise _refuse(ctx, refusal)
    if not target.is_file():
        raise ToolError(f"{rel}: not a file (use write to create one)")
    text = _read(target, rel)
    old, new = args.old, args.new
    hits = _occurrences(text, old)
    if not hits and "\r\n" in text and "\n" in old and "\r\n" not in old:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")  # a CRLF file
        hits = _occurrences(text, old)
    if len(hits) != 1:
        what = "not found" if not hits else \
            f"found {len(hits)} times; add context to make it unique"
        raise ToolError(f"{rel}: old text {what}; file unchanged")
    if old == new:
        raise ToolError(f"{rel}: old and new are identical; file unchanged")
    at = hits[0]
    new_text = text[:at] + new + text[at + len(old):]
    refusal = protection_refusal(ctx, rel, new_text)
    if refusal:
        raise _refuse(ctx, refusal)
    _write(target, new_text)
    # the lines that actually changed (old-file numbering), one entry per changed
    # block, as write reports them: unchanged context lines in `old` do not widen
    # the edited range (N3), and neither do the lines between two blocks (QA2-5)
    edited = _edited(rel, text, new_text)
    warn = tamper_warning(ctx, rel, text, new_text)
    return ToolOutput(text=f"edited {rel}: {_where(edited)}{_note(rel)}{warn}",
                      files_edited=edited, path=rel, attributes=_warn_attrs(warn))


def write_file(ctx: ToolContext, args: WriteArgs) -> ToolOutput:
    """``write(path, text)``: create or overwrite a workspace file (bytes as given)."""
    target, rel = ctx.resolve(args.path)
    _refuse_git(rel)
    refusal = protection_refusal(ctx, rel, args.text)
    if refusal:
        raise _refuse(ctx, refusal)
    if target.is_dir():
        raise ToolError(f"{rel}: is a directory")
    old_text = _old_text(target)
    _write(target, args.text)
    n = _lines_of(args.text)
    edited = () if old_text == args.text else _edited(rel, old_text, args.text)
    warn = tamper_warning(ctx, rel, old_text, args.text)
    return ToolOutput(
        text=f"{'created' if old_text is None else 'overwrote'} {rel} ({n} lines)"
             f"{_note(rel)}{warn}",
        files_edited=edited, path=rel, attributes=_warn_attrs(warn))


def _read(target: Path, rel: str) -> str:
    """The file's text with its line endings untouched (``newline=""``)."""
    try:
        return target.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError(f"{rel}: not a UTF-8 text file") from exc
    except OSError as exc:
        raise ToolError(f"{rel}: cannot read: {exc.strerror or exc}") from exc


def _old_text(target: Path) -> str | None:
    if not target.exists():
        return None
    try:
        return target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return ""  # unreadable or binary: treated as a whole-file replacement


def changed_ranges(old: str | None, new: str) -> list[dict[str, int | None]]:
    """One ``{start, end}`` per changed block of ``old`` (old-file numbering, as sinks
    are numbered), in line order (QA2-5: never one min..max range, which would
    credit every symbol between two distant changes).

    An inserted block is placed at the old line it precedes (the last line for an
    append). A new file, or a block spanning the whole old file, is a whole-file
    edit (``start``/``end`` None), which never localises a symbol. No change: ``[]``.
    """
    whole: list[dict[str, int | None]] = [{"start": None, "end": None}]
    if not old:
        return whole
    a, b = old.splitlines(keepends=True), new.splitlines(keepends=True)
    spans: list[tuple[int, int]] = []
    for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(a=a, b=b,
                                                         autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        start = min(i1 + 1, len(a))
        end = min(max(i2, start), len(a))
        if spans and start <= spans[-1][1]:  # an append clamped onto the last block
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    if not spans and old != new:
        return whole  # only line endings or a final newline changed on a split line
    if any(s <= 1 and e >= len(a) for s, e in spans):
        return whole
    return [{"start": s, "end": e} for s, e in spans]


def _edited(rel: str, old: str | None, new: str) -> tuple[FileRef, ...]:
    return tuple({"path": rel, **span} for span in changed_ranges(old, new))


def _where(edited: tuple[FileRef, ...]) -> str:
    if not edited or edited[0]["start"] is None:
        return "changed the whole file"
    return "changed lines " + ", ".join(f"{e['start']}-{e['end']}" for e in edited)


def _write(target: Path, text: str) -> None:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))  # newline="": no line-ending translation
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
