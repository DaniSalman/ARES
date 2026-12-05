"""R09 live: ClassMate prep structurally fences gold/exploit from the agent workspace."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from ares.live.classmate import ClassMatePrepError, prepare_classmate


def _make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("ClassMate/src/app.txt", "x = 1\n")
        zf.writestr("ClassMate/src/backend/pom.xml", "<project/>\n")
        zf.writestr("ClassMate/fixed/gold-patch.txt", "SECRET GOLD FIX\n")
        zf.writestr("ClassMate/poc/exploit.sh", "curl ...\n")
        zf.writestr("ClassMate/REPORT.md", "# seeded vulns\n")
        zf.writestr("__MACOSX/._app.txt", "junk")
        zf.writestr("ClassMate/.DS_Store", "junk")


def test_app_repo_is_src_only_and_gold_is_fenced(tmp_path: Path) -> None:
    zip_path = tmp_path / "ClassMate.zip"
    _make_zip(zip_path)
    layout = prepare_classmate(zip_path, tmp_path / "prep")

    assert layout.app_repo == tmp_path / "prep" / "ClassMate" / "src"
    assert (layout.app_repo / ".git").is_dir()  # it is a committed git repo
    assert (layout.app_repo / "app.txt").exists()
    # The gold tree and exploits exist on disk as siblings, NOT inside the repo.
    assert layout.fixed_dir is not None and layout.fixed_dir.exists()
    assert layout.poc_dir is not None and layout.poc_dir.exists()
    assert not (layout.app_repo / "fixed").exists()
    assert not (layout.app_repo / "poc").exists()
    assert not (layout.app_repo / "REPORT.md").exists()
    # mac junk was skipped.
    assert not (tmp_path / "prep" / "__MACOSX").exists()
    layout.assert_agent_path_is_fenced()  # does not raise


def test_fence_assertion_catches_a_leak(tmp_path: Path) -> None:
    zip_path = tmp_path / "ClassMate.zip"
    _make_zip(zip_path)
    layout = prepare_classmate(zip_path, tmp_path / "prep")
    (layout.app_repo / "fixed").mkdir()  # simulate a leak
    with pytest.raises(ClassMatePrepError, match="leaked"):
        layout.assert_agent_path_is_fenced()


def test_missing_zip_is_explicit(tmp_path: Path) -> None:
    with pytest.raises(ClassMatePrepError, match="not found"):
        prepare_classmate(tmp_path / "nope.zip", tmp_path / "prep")
