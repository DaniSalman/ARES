"""Symlink-safe host reads and writes in arm-controlled trees (M3-fix N1).

An arm's shell runs in a container with its workspace bind-mounted, so anything
in that tree may be a symlink the arm planted, pointing at a host path (``../../
.env``, ``/Users/...``), or a FIFO that blocks a reader. When the harness reads
from or writes to such a tree *on the host* (phased revert, sample apply, the
baseline's edit tracking, tree diffs), plain ``open``/``shutil.copy*`` would
follow the link.

Every function here walks the relative path one component at a time from a
directory file descriptor with ``O_NOFOLLOW | O_DIRECTORY`` (an ``openat``
walk), so:

- no parent component may be a symlink (or anything but a real directory):
  the call refuses with :class:`UnsafePathError`. The walk is race-free, so
  swapping a parent for a link mid-call does not help;
- the leaf is opened with ``O_NOFOLLOW`` (and ``O_NONBLOCK`` for reads, so a
  FIFO cannot hang the harness), and must be a regular file to be read;
- a write first removes whatever is at the leaf (symlink, FIFO, directory,
  hard link) and then creates a fresh file with ``O_CREAT | O_EXCL |
  O_NOFOLLOW``, so it never writes through anything.

``rel`` must be relative, with no ``..`` or empty components; the root itself is
trusted (the harness created it).
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
from pathlib import Path, PurePosixPath

# O_DIRECTORY/O_NOFOLLOW are POSIX-only. Guard them so this module *imports* on a
# non-POSIX orchestrator (e.g. the Windows ARES launcher process); the open* helpers
# below still use the real flags and only ever run inside the Linux sandbox, where
# they exist, so confinement is unchanged there.
_DIR_FLAGS = (
    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_CLOEXEC", 0)
)


class UnsafePathError(OSError):
    """The path leaves the tree, or a component is a symlink or not a directory."""


def parts_of(rel: str) -> tuple[str, ...]:
    """The components of a tree-relative path; refuses absolute, ``..`` and empty ones."""
    if not rel or "\x00" in rel:
        raise UnsafePathError(errno.EINVAL, "empty or NUL path", rel)
    p = PurePosixPath(rel)
    if p.is_absolute() or any(x in ("..", "") for x in p.parts) or not p.parts:
        raise UnsafePathError(errno.EINVAL, "not a plain relative path", rel)
    parts = tuple(x for x in p.parts if x != ".")
    if not parts:
        raise UnsafePathError(errno.EINVAL, "names the tree root", rel)
    return parts


def _open_parent(root: Path, rel: str, *, create: bool) -> tuple[int, str]:
    """``(fd of the leaf's parent directory, leaf name)``; the caller closes the fd."""
    parts = parts_of(rel)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    try:
        for name in parts[:-1]:
            try:
                nfd = os.open(name, _DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                os.mkdir(name, 0o755, dir_fd=fd)
                nfd = os.open(name, _DIR_FLAGS, dir_fd=fd)
            except OSError as exc:  # ELOOP / ENOTDIR: a symlink or a file in the way
                raise UnsafePathError(exc.errno or errno.ELOOP,
                                      f"parent component {name!r} is not a real directory",
                                      rel) from exc
            os.close(fd)
            fd = nfd
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def _lstat(name: str, dir_fd: int) -> os.stat_result | None:
    try:
        return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def is_regular(root: Path, rel: str) -> bool:
    """True if ``rel`` is a regular file reached without any symlink."""
    try:
        fd, name = _open_parent(root, rel, create=False)
    except OSError:
        return False
    try:
        st = _lstat(name, fd)
        return st is not None and stat.S_ISREG(st.st_mode)
    finally:
        os.close(fd)


_ABSENT = frozenset({errno.ENOENT, errno.ELOOP, errno.ENOTDIR, errno.EISDIR, errno.ENXIO})


def read_bytes(root: Path, rel: str) -> bytes | None:
    """``rel``'s bytes if it is a regular file reached without symlinks, else ``None``
    (missing, a symlink, a FIFO, a directory, or a symlinked parent).

    Any other error (e.g. a regular file the harness may not read) is raised: an
    unreadable file is not an absent one."""
    try:
        fd, name = _open_parent(root, rel, create=False)
    except (FileNotFoundError, UnsafePathError):
        return None
    try:
        try:
            ffd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                          | getattr(os, "O_CLOEXEC", 0), dir_fd=fd)
        except OSError as exc:
            if exc.errno in _ABSENT:
                return None
            raise
        with os.fdopen(ffd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(ffd).st_mode):
                return None
            return fh.read()
    finally:
        os.close(fd)


def file_mode(root: Path, rel: str) -> int | None:
    """Permission bits of a regular file (no symlinks followed), else ``None``."""
    try:
        fd, name = _open_parent(root, rel, create=False)
    except OSError:
        return None
    try:
        st = _lstat(name, fd)
        return stat.S_IMODE(st.st_mode) if st is not None and stat.S_ISREG(st.st_mode) else None
    finally:
        os.close(fd)


def _remove_leaf(name: str, fd: int) -> None:
    st = _lstat(name, fd)
    if st is None:
        return
    if stat.S_ISDIR(st.st_mode):
        shutil.rmtree(name, dir_fd=fd)  # symlink-attack-safe on POSIX (no follow)
    else:
        os.unlink(name, dir_fd=fd)  # a symlink is removed, never its target


def write_bytes(root: Path, rel: str, data: bytes, mode: int = 0o644) -> None:
    """Replace ``rel`` with a fresh regular file holding ``data``.

    Missing parents are created; a parent that is a symlink or a file refuses
    (:class:`UnsafePathError`). Whatever was at the leaf is removed first, then
    the file is created with ``O_EXCL | O_NOFOLLOW``, so nothing is written
    through a link."""
    fd, name = _open_parent(root, rel, create=True)
    try:
        _remove_leaf(name, fd)
        ffd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                      | getattr(os, "O_CLOEXEC", 0), mode & 0o777, dir_fd=fd)
        with os.fdopen(ffd, "wb") as fh:
            os.fchmod(ffd, mode & 0o777)  # the umask may have narrowed O_CREAT's mode
            fh.write(data)
    finally:
        os.close(fd)


def remove(root: Path, rel: str) -> None:
    """Remove ``rel`` (file, symlink or directory) without following links; a
    missing path is fine, a symlinked parent refuses (:class:`UnsafePathError`)."""
    try:
        fd, name = _open_parent(root, rel, create=False)
    except FileNotFoundError:
        return
    try:
        _remove_leaf(name, fd)
    finally:
        os.close(fd)


def copy_file(src_root: Path, dst_root: Path, rel: str) -> bool:
    """Make ``dst_root/rel`` equal ``src_root/rel``: copy a regular file (mode kept)
    or, when the source is missing or not a regular file, remove the destination.
    Returns True if a file was copied."""
    data = read_bytes(src_root, rel)
    if data is None:
        remove(dst_root, rel)
        return False
    mode = file_mode(src_root, rel)
    write_bytes(dst_root, rel, data, mode if mode is not None else 0o644)  # 0o000 is kept
    return True
