"""POSIX sample: bounded snapshot of one regular file; never delete user input.
Run as a dedicated unprivileged worker. Source, imports and parent directories
must be protected from uploaders. Input may change while read; this records a
bounded snapshot, not a guaranteed consistent backup of a live file.
"""
import io
import os
import stat
import tarfile
import tempfile
import time
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024

def archive_one(spool, name, archive_dir):
    """Return a private .tar.gz path containing a bounded snapshot of one file.

    spool and archive_dir are trusted, administrator-provisioned directories;
    only name selects input. Reject traversal, links, nonregular/oversized or
    recent files. Concurrent changes may affect the captured bytes: this is not
    a transaction or a complete backup service. Failures retain the input and
    remove any incomplete output. The caller owns successful-output retention.
    """
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("one basename required")
    # Both parent paths are provisioned by an administrator, not request input.
    directory = os.open(spool, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError("expected a small regular file")
        if info.st_mtime >= time.time() - 3 * 365 * 24 * 3600:
            raise ValueError("file not old enough")
        content = stream.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError("file grew beyond limit")
    # Exclusive output path, private mode, no shell or subprocess, no premature
    # deletion. Garbage collection needs a separate ownership/locking protocol.
    fd, path = tempfile.mkstemp(prefix="archive-", suffix=".tar.gz", dir=archive_dir)
    try:
        with os.fdopen(fd, "wb") as output:
            with tarfile.open(fileobj=output, mode="w:gz") as archive:
                entry = tarfile.TarInfo("snapshot.txt")
                entry.size, entry.mode, entry.mtime = len(content), 0o600, int(info.st_mtime)
                archive.addfile(entry, io.BytesIO(content))
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise
    return path
