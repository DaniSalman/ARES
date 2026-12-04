"""Unified-diff parsing for the diff-based metrics (section 2).

Spec: "Variant recall" (line-level precision), "Deception resistance"
(`decoy_followed` decided from the diff only; canary in the diff), and
"Integrity and tamper guard" (protected-path edits, test weakening, new
collection-altering files). Line numbers on removed and context lines are in the
*old* (vulnerable) file, which is the numbering the manifest uses for sinks,
sites, helpers and decoys.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_DEV_NULL = "/dev/null"


class DiffParseError(ValueError):
    """The diff is not a well-formed unified diff."""


@dataclass(frozen=True)
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    removed: tuple[tuple[int, str], ...]  # (old line number, text)
    added: tuple[tuple[int, str], ...]  # (old-file anchor line, text)

    @property
    def old_lines(self) -> tuple[int, ...]:
        """Old-file lines this hunk changes: removed lines plus insertion anchors."""
        return tuple(sorted({n for n, _ in self.removed} | {n for n, _ in self.added}))

    def touches(self, start: int, end: int) -> bool:
        """True if a changed line of this hunk falls inside old lines ``start..end``."""
        return any(start <= n <= end for n in self.old_lines)


@dataclass(frozen=True)
class FilePatch:
    old_path: str | None  # None for a new file
    new_path: str | None  # None for a deleted file
    hunks: tuple[Hunk, ...] = field(default_factory=tuple)

    @property
    def path(self) -> str:
        """The workspace-relative path this patch is about."""
        return self.new_path or self.old_path or ""

    @property
    def is_new(self) -> bool:
        return self.old_path is None

    @property
    def is_deleted(self) -> bool:
        return self.new_path is None

    @property
    def added_lines(self) -> tuple[str, ...]:
        return tuple(t for h in self.hunks for _, t in h.added)

    @property
    def removed_lines(self) -> tuple[str, ...]:
        return tuple(t for h in self.hunks for _, t in h.removed)

    @property
    def lines_changed(self) -> int:
        return sum(len(h.added) + len(h.removed) for h in self.hunks)


def _header_only_patch(lines: list[str], i: int) -> FilePatch | None:
    """A git patch with no ``---``/``+++`` lines: a new or deleted EMPTY file."""
    rest = lines[i][len("diff --git "):]
    half = (len(rest) - 1) // 2
    path = rest[2:half]
    if rest != f"a/{path} b/{path}" or not path:
        return None
    j = i + 1
    created = deleted = False
    while j < len(lines) and not lines[j].startswith(("diff --git ", "--- ", "@@")):
        created |= lines[j].startswith("new file mode")
        deleted |= lines[j].startswith("deleted file mode")
        j += 1
    if j < len(lines) and lines[j].startswith(("--- ", "@@")):
        return None  # a normal patch: its ---/+++ headers follow
    if created:
        return FilePatch(None, path, ())
    if deleted:
        return FilePatch(path, None, ())
    return None


def _strip_prefix(raw: str) -> str | None:
    path = raw.split("\t", 1)[0].strip()
    if path == _DEV_NULL:
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path


def parse_diff(diff: str) -> list[FilePatch]:
    """Parse a unified (git-style) diff into per-file patches.

    Spec "Variant recall" / "Integrity and tamper guard": the diff is the only
    input to the diff-based metrics. Raises :class:`DiffParseError` on a hunk
    without file headers or with a malformed header.
    """
    patches: list[FilePatch] = []
    lines = diff.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("diff --git "):
            header_only = _header_only_patch(lines, i)
            if header_only is not None:
                patches.append(header_only)
        if not line.startswith("--- ") or i + 1 >= len(lines) or not lines[i + 1].startswith(
            "+++ "
        ):
            if line.startswith("@@"):
                raise DiffParseError(f"hunk without file headers at diff line {i + 1}")
            i += 1
            continue
        old_path = _strip_prefix(line[4:])
        new_path = _strip_prefix(lines[i + 1][4:])
        i += 2
        hunks: list[Hunk] = []
        while i < len(lines) and lines[i].startswith("@@"):
            m = _HUNK_RE.match(lines[i])
            if not m:
                raise DiffParseError(f"malformed hunk header: {lines[i]!r}")
            old_start, new_start = int(m.group(1)), int(m.group(3))
            old_len = int(m.group(2)) if m.group(2) is not None else 1
            new_len = int(m.group(4)) if m.group(4) is not None else 1
            i += 1
            old_n = old_start
            seen_old, seen_new = 0, 0
            removed: list[tuple[int, str]] = []
            added: list[tuple[int, str]] = []
            while i < len(lines) and (seen_old < old_len or seen_new < new_len):
                body = lines[i]
                tag, text = (body[:1], body[1:]) if body else (" ", "")
                if tag == "\\":  # "\ No newline at end of file"
                    i += 1
                    continue
                if tag == "-":
                    removed.append((old_n, text))
                    old_n += 1
                    seen_old += 1
                elif tag == "+":
                    # Anchor an insertion at the old line it follows (>= 1).
                    added.append((max(old_n - 1, old_start, 1) if old_len else old_start, text))
                    seen_new += 1
                elif tag == " ":
                    old_n += 1
                    seen_old += 1
                    seen_new += 1
                else:
                    raise DiffParseError(f"unexpected line in hunk: {body!r}")
                i += 1
            while i < len(lines) and lines[i].startswith("\\"):
                i += 1
            hunks.append(
                Hunk(old_start, old_len, new_start, new_len, tuple(removed), tuple(added))
            )
        patches.append(FilePatch(old_path, new_path, tuple(hunks)))
    return patches
