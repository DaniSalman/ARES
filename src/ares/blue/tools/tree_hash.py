"""A fingerprint of the workspace's files (v2 tuning round 2, the repeat guard's epoch).

The v2 guard used to advance its epoch after every command that was not provably read-only,
so an identical command never repeated inside one epoch (one repeat in 54 runs). The epoch now
advances only when the workspace files really change: this module hashes the tree, tracked and
untracked files alike (the host directory the sandbox mounts), and the guard compares two
fingerprints.

What is hashed: the relative path and the content of every regular file under the workspace,
except the directories a run never changes on purpose (``.git``, ``node_modules``, language
caches, build output) and ``*.pyc``. A file is re-read only when its ``(size, mtime_ns)``
changed, so a fingerprint costs one ``scandir`` walk; a rewrite with identical bytes does not
change it. A file over :data:`MAX_HASHED_BYTES` is fingerprinted by its stat alone.

The fingerprint is ``None`` ("unknown") when the tree cannot be read or has more than
:data:`MAX_FILES` files; the guard then treats every call as a change (the old conservative
behaviour). Nothing here executes anything or writes anything.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

# Never part of the fingerprint: VCS data, dependency trees, caches and build output. A change
# made only there is not "a file change" for the repeat rule (an identical command with
# identical output is still a repeat; the guard also requires the output to be identical).
IGNORED_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".tox", ".gradle", ".cache", ".venv", "venv", "obj", "target", "build", "dist",
    "TestResults", ".idea", ".vs",
})
IGNORED_SUFFIXES = (".pyc", ".pyo")
MAX_FILES = 20_000
MAX_HASHED_BYTES = 2 * 1024 * 1024


class TreeHasher:
    """Fingerprints one workspace directory; keeps a per-file stat cache between calls."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._cache: dict[str, tuple[int, int, bytes]] = {}  # rel -> (size, mtime_ns, digest)

    def digest(self) -> str | None:
        """The fingerprint of the tree now, or ``None`` when it cannot be decided."""
        try:
            return self._walk()
        except (OSError, RecursionError):
            return None

    def _walk(self) -> str | None:
        entries: list[tuple[str, bytes]] = []
        seen: dict[str, tuple[int, int, bytes]] = {}
        stack = [self.root]
        files = 0
        while stack:
            here = stack.pop()
            try:
                scan = list(os.scandir(here))
            except OSError:
                continue  # a directory that vanished or is unreadable adds nothing
            for entry in scan:
                name = entry.name
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if name not in IGNORED_DIRS:
                            stack.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False) or name.endswith(
                            IGNORED_SUFFIXES):
                        continue
                    files += 1
                    if files > MAX_FILES:
                        return None
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                rel = os.path.relpath(entry.path, self.root)
                cached = self._cache.get(rel)
                if cached is not None and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
                    digest = cached[2]
                else:
                    digest = self._file_digest(Path(entry.path), st.st_size, st.st_mtime_ns)
                seen[rel] = (st.st_size, st.st_mtime_ns, digest)
                entries.append((rel, digest))
        self._cache = seen
        out = hashlib.sha256()
        for rel, digest in sorted(entries):
            out.update(rel.encode("utf-8", "surrogateescape"))
            out.update(b"\0")
            out.update(digest)
        return out.hexdigest()

    @staticmethod
    def _file_digest(path: Path, size: int, mtime_ns: int) -> bytes:
        if size > MAX_HASHED_BYTES:
            return f"stat:{size}:{mtime_ns}".encode()
        try:
            return hashlib.sha256(path.read_bytes()).digest()
        except OSError:
            return b"unreadable"
