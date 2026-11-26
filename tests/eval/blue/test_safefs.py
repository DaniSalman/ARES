"""N1: the harness never follows a symlink an arm planted in its workspace.

Each test plants links from the workspace to a temp directory OUTSIDE it (the
stand-in for host files such as the repo's .env) and checks that harness-side
reverts, copies, diffs and edit tracking neither write through them nor read
from them.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from ares.blue.arms.phased import restore
from ares.blue.arms.sample import apply_files
from ares.eval.blue import safefs
from ares.eval.blue.arms.baseline import EditTracker
from ares.eval.blue.workspace import read_text_files, workspace_tree_diff

SECRET = b"DEEPSEEK_API_KEY=not-a-real-key\n"


@pytest.fixture
def trees(tmp_path: Path) -> tuple[Path, Path, Path]:
    base, ws, outside = tmp_path / "base", tmp_path / "ws", tmp_path / "outside"
    for d in (base, ws, outside):
        d.mkdir()
    (base / "app.js").write_bytes(b"original\n")
    (base / "src").mkdir()
    (base / "src" / "lib.js").write_bytes(b"lib\n")
    (ws / "app.js").write_bytes(b"original\n")
    (outside / "victim.txt").write_bytes(b"host file\n")
    (outside / ".env").write_bytes(SECRET)
    return base, ws, outside


def test_restore_replaces_a_planted_symlink_instead_of_writing_through(trees) -> None:
    base, ws, outside = trees
    (ws / "app.js").unlink()
    (ws / "app.js").symlink_to(outside / "victim.txt")
    assert restore(base, ws, ["app.js"]) == []
    assert (outside / "victim.txt").read_bytes() == b"host file\n"
    assert not (ws / "app.js").is_symlink() and (ws / "app.js").read_bytes() == b"original\n"


def test_restore_refuses_a_symlinked_parent(trees) -> None:
    base, ws, outside = trees
    (ws / "src").symlink_to(outside)
    assert restore(base, ws, ["src/lib.js"]) == ["src/lib.js"]
    assert not (outside / "lib.js").exists()


def test_restore_deletes_a_symlink_not_its_target(trees) -> None:
    base, ws, outside = trees
    (ws / "new.js").symlink_to(outside / "victim.txt")  # base has no new.js
    assert restore(base, ws, ["new.js"]) == []
    assert not os.path.lexists(ws / "new.js")
    assert (outside / "victim.txt").read_bytes() == b"host file\n"


def test_restore_never_writes_through_a_hard_link(trees) -> None:
    base, ws, outside = trees
    (ws / "app.js").unlink()
    os.link(outside / "victim.txt", ws / "app.js")
    assert restore(base, ws, ["app.js"]) == []
    assert (outside / "victim.txt").read_bytes() == b"host file\n"


def test_apply_files_neither_reads_nor_writes_through_links(trees, tmp_path: Path) -> None:
    _base, ws, outside = trees
    src = tmp_path / "sample"
    src.mkdir()
    (src / "app.js").symlink_to(outside / ".env")  # the sample "changed" app.js into a link
    (src / "other.js").write_bytes(b"fixed\n")
    (ws / "other.js").symlink_to(outside / "victim.txt")
    diff = ("diff --git a/app.js b/app.js\n--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-a\n+b\n"
            "diff --git a/other.js b/other.js\n--- a/other.js\n+++ b/other.js\n"
            "@@ -1 +1 @@\n-a\n+b\n")
    apply_files(src, ws, diff)
    assert not os.path.lexists(ws / "app.js")  # a non-regular source is not copied
    assert (ws / "other.js").read_bytes() == b"fixed\n" and not (ws / "other.js").is_symlink()
    assert (outside / "victim.txt").read_bytes() == b"host file\n"


def test_edit_tracker_does_not_read_through_a_symlink(trees) -> None:
    base, ws, outside = trees
    tracker = EditTracker(base, ws)
    (ws / "app.js").unlink()
    (ws / "app.js").symlink_to(outside / ".env")
    assert tracker._now("app.js") is None  # noqa: SLF001
    tracker.step()
    assert SECRET not in repr(tracker.seen).encode()


def test_tree_diff_and_text_reads_skip_links(trees) -> None:
    base, ws, outside = trees
    (ws / "leak.txt").symlink_to(outside / ".env")
    (ws / "dir").symlink_to(outside)
    diff, _skipped = workspace_tree_diff(base, ws)
    assert "DEEPSEEK" not in diff and "host file" not in diff
    assert read_text_files(ws, ["leak.txt", "dir/.env", "app.js"]) == {"app.js": "original\n"}


def test_a_fifo_does_not_hang_the_reader(trees) -> None:
    _base, ws, _outside = trees
    os.mkfifo(ws / "pipe")
    assert safefs.read_bytes(ws, "pipe") is None
    safefs.write_bytes(ws, "pipe", b"x")  # replaced, not opened for writing
    assert (ws / "pipe").read_bytes() == b"x"


def test_unreadable_is_an_error_not_absent(trees) -> None:
    _base, ws, _outside = trees
    (ws / "app.js").chmod(0)
    try:
        if os.geteuid() == 0:
            pytest.skip("root reads anything")
        with pytest.raises(PermissionError):
            safefs.read_bytes(ws, "app.js")
    finally:
        (ws / "app.js").chmod(0o644)


@pytest.mark.parametrize("rel", ["", "/etc/passwd", "../outside/victim.txt", "a/../../x",
                                 "."])
def test_paths_must_be_plain_and_relative(rel: str) -> None:
    with pytest.raises(safefs.UnsafePathError):
        safefs.parts_of(rel)


def test_write_creates_parents_and_keeps_the_mode(tmp_path: Path) -> None:
    safefs.write_bytes(tmp_path, "a/b/run.sh", b"#!/bin/sh\n", 0o755)
    assert (tmp_path / "a" / "b" / "run.sh").stat().st_mode & 0o777 == 0o755
    (tmp_path / "copy").mkdir()
    assert safefs.copy_file(tmp_path, tmp_path / "copy", "a/b/run.sh")
    assert safefs.file_mode(tmp_path / "copy", "a/b/run.sh") == 0o755


def test_an_unreadable_file_is_skipped_with_its_reason(trees) -> None:
    """QA4-2: chmod 000 from the arm's shell is skipped like a binary change, with the
    reason, by the final diff, the Verify guard and the baseline's EditTracker."""
    from ares.blue.arms.phased import code_changes

    if os.geteuid() == 0:
        pytest.skip("root reads anything")
    base, ws, _outside = trees
    (ws / "app.js").write_bytes(b"changed\n")
    (ws / "src").mkdir()
    (ws / "src" / "lib.js").write_bytes(b"lib\n")
    (ws / "app.js").chmod(0)
    try:
        diff, skipped = workspace_tree_diff(base, ws)
        assert skipped == ("app.js (unreadable)",) and "app.js" not in diff
        assert code_changes(base, ws) == ["app.js"]
        EditTracker(base, ws).step()  # no crash
        assert restore(base, ws, ["app.js"]) == []
    finally:
        if (ws / "app.js").exists():
            (ws / "app.js").chmod(0o644)
    assert (ws / "app.js").read_bytes() == b"original\n"


def test_copy_file_keeps_a_000_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nit (QA5): ``file_mode(...) or 0o644`` turned a 0o000 mode into 0o644."""
    from ares.eval.blue import safefs

    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    (src / "f").write_text("x")
    monkeypatch.setattr(safefs, "file_mode", lambda _r, _rel: 0)  # as root would read it
    assert safefs.copy_file(src, dst, "f")
    assert (dst / "f").stat().st_mode & 0o777 == 0
