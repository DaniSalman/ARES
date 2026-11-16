#!/usr/bin/env python3
"""Verified-source loader for the one import-free helper shipped in this lab.

Threat model: an uploader might alter a deployment file or cache, but cannot
modify this loader, its embedded release digest, Python, or trusted parents.
The loader rejects unsafe local permissions, symlinks and oversized/nonregular
source files, then compiles the exact verified buffer; it never loads a .pyc.

Deployment parents and runtime dependencies still require OS-level protection.
This check is a fail-closed guard, not an installer or a signature system.
"""
import argparse
import hashlib
import hmac
import os
import stat
from pathlib import Path

EXPECTED_SHA256 = "544309d29b69860f60ce82b56fc9aa298f9440e128e5f66f5e2eb1c4ebe49554"
MAX_SOURCE_BYTES = 65536


def check_metadata(info, *, directory=False):
    """Accept only administrator/worker-owned objects without group/world writes.

    Worker-owned files support a normal-user lab. Real privileged deployments
    should use administrator ownership and a separate unprivileged worker UID.
    """
    correct_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not correct_type or info.st_mode & 0o022 or info.st_uid not in {0, os.geteuid()}:
        raise ValueError("unsafe deployment ownership, permissions, or file type")


def read_source_file(deployment):
    """Open relative to a pinned directory, reject links, and bound the read."""
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        directory = os.open(Path(deployment).absolute(), flags | os.O_DIRECTORY)
        try:
            check_metadata(os.fstat(directory), directory=True)
            try:
                cache = os.stat("__pycache__", dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                check_metadata(cache, directory=True)
            source = os.open("helper.py", flags | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(source, "rb") as stream:
                info = os.fstat(stream.fileno())
                check_metadata(info)
                if info.st_size > MAX_SOURCE_BYTES:
                    raise ValueError("helper source too large")
                raw = stream.read(MAX_SOURCE_BYTES + 1)
                if len(raw) > MAX_SOURCE_BYTES:
                    raise ValueError("helper source grew beyond limit")
                return raw
        finally:
            os.close(directory)
    except OSError as exc:
        raise ValueError("cannot safely open helper deployment") from exc


def load_verified_helper(deployment):
    """Authenticate bytes before compiling; never re-read after verification."""
    raw = read_source_file(deployment)
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), EXPECTED_SHA256):
        raise ValueError("source integrity verification failed")
    source = str(Path(deployment).absolute() / "helper.py")
    namespace = {"__name__": "archive_helper", "__file__": source}
    exec(compile(raw, source, "exec"), namespace)
    return namespace


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("deployment")
    args = parser.parse_args()
    try:
        module = load_verified_helper(args.deployment)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print(module["archive_label"]())


if __name__ == "__main__":
    main()
