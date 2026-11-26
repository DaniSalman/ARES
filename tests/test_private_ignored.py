"""The private baseline copy under ``vuln/`` is ignored by the committed .gitignore.

Checked with ``git check-ignore --no-index`` against the committed ``.gitignore``
rules only (not ``.git/info/exclude``), so the guard holds in a fresh clone.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
GIT = shutil.which("git") or "git"

pytestmark = pytest.mark.skipif(not Path(GIT).is_absolute() or not (REPO / ".git").exists(),
                                reason="needs git and a checkout")


@pytest.mark.parametrize("path", ["vuln/oa/README.md", "vuln/oa/src/app.cs", "vuln/x"])
def test_vuln_dir_is_ignored_by_committed_gitignore(path: str) -> None:
    res = subprocess.run(  # noqa: S603 - fixed argv, absolute git
        [GIT, "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index", "-v", path],
        cwd=REPO, capture_output=True, text=True, timeout=30, check=False,
    )
    assert res.returncode == 0, res.stderr
    assert res.stdout.split(":", 1)[0] == ".gitignore", res.stdout


def test_nothing_under_vuln_is_tracked() -> None:
    res = subprocess.run([GIT, "ls-files", "--", "vuln"],  # noqa: S603
                         cwd=REPO, capture_output=True, text=True, timeout=30, check=True)
    assert res.stdout == ""
