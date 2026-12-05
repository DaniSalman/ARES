"""Prepare the ClassMate application from the operator's ZIP (R09, §11.1, §19.2).

The ZIP holds the seeded-vulnerability app (``ClassMate/src``) alongside material
that must NEVER reach the agent loop: ``fixed/`` (the gold patches), ``poc/`` (the
exploits), ``REPORT.md``/``VERIFICATION.md`` (ground truth), and the ``demo/``
harness. §19.2 forbids disclosing gold patches or scoring material through Blue's
workspace, and §11.1 forbids substituting a lab ``fixed/`` tree for Blue's
candidate.

The fence here is **structural**: the app git repo — the accepted-source parent
the loop builds on, and the separate private ClassMate demo repo — is rooted at
``ClassMate/src`` only. ``fixed/``, ``poc/``, ``demo/`` and the reports are
*siblings* of ``src/``, so a repo rooted at ``src/`` cannot contain them and the
git layer can never hand them to Blue. The gold tree stays on disk for the
operator's own grading, outside the agent path.
"""

from __future__ import annotations

import subprocess  # noqa: S404 - fixed git argv, never a shell
import zipfile
from dataclasses import dataclass
from pathlib import Path

_GIT_IDENTITY = ("-c", "user.name=ARES prep", "-c", "user.email=ares-prep@localhost")
# Paths inside the extracted ClassMate/ that must stay OUT of the app repo.
_FENCED = ("fixed", "poc", "demo", "graph-demo", "REPORT.md", "VERIFICATION.md")


class ClassMatePrepError(RuntimeError):
    """The ClassMate source could not be prepared from the ZIP."""


@dataclass(frozen=True)
class ClassMateLayout:
    """Where the prepared ClassMate pieces live after :func:`prepare_classmate`."""

    prep_root: Path
    classmate_dir: Path  # prep_root/ClassMate
    app_repo: Path  # ClassMate/src — the git repo the loop builds on (the demo repo)
    report_path: Path | None  # ClassMate/REPORT.md — ground truth, OPERATOR-ONLY (fenced)
    fixed_dir: Path | None  # ClassMate/fixed — gold patches, OPERATOR-ONLY (fenced)
    poc_dir: Path | None  # ClassMate/poc — exploits, OPERATOR-ONLY (fenced)

    def assert_agent_path_is_fenced(self) -> None:
        """Fail if any gold/exploit/report leaked under the app repo (§19.2)."""
        leaked = [name for name in _FENCED if (self.app_repo / name).exists()]
        if leaked:
            raise ClassMatePrepError(
                f"gold/exploit material leaked into the agent workspace: {', '.join(leaked)}"
            )


def _extract(zip_path: Path, dest: Path) -> None:
    """Extract the ZIP into ``dest``, skipping mac junk and un-creatable symlinks."""
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            name = info.filename
            if name.startswith("__MACOSX/") or "/__MACOSX/" in name or name.endswith(".DS_Store"):
                continue
            target = (dest / name).resolve()
            if not str(target).startswith(str(dest.resolve())):
                continue  # zip-slip guard: never write outside dest
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zf.open(info) as srcf, target.open("wb") as out:
                    out.write(srcf.read())
            except OSError:
                # A symlink/special entry that Windows cannot create — skip it; the
                # app source (plain files) still extracts fully.
                continue


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed git argv, no shell
        ["git", *args],  # noqa: S607 - git resolved from PATH, like the rest of the repo
        cwd=repo, capture_output=True, text=True, check=False,
    )
    if done.returncode != 0:
        raise ClassMatePrepError(f"git {' '.join(args[:2])} failed: {done.stderr.strip()[:300]}")
    return done.stdout.strip()


def prepare_classmate(
    zip_path: Path, prep_root: Path, *, reextract: bool = False
) -> ClassMateLayout:
    """Extract the ZIP (idempotent) and establish the app git repo rooted at ``src``.

    Returns a :class:`ClassMateLayout`. The returned ``app_repo`` is a git repo of
    ``ClassMate/src`` only (committed once as the base/accepted parent); the gold
    ``fixed/`` tree, ``poc/`` exploits and the reports are left as siblings on disk,
    never inside the repo. Raises :class:`ClassMatePrepError` on any problem, and
    verifies the fence before returning.
    """
    zip_path = zip_path.expanduser()
    prep_root = prep_root.expanduser()
    if not zip_path.is_file():
        raise ClassMatePrepError(f"ClassMate ZIP not found at {zip_path}")

    classmate = prep_root / "ClassMate"
    src = classmate / "src"
    if reextract or not src.is_dir():
        prep_root.mkdir(parents=True, exist_ok=True)
        _extract(zip_path, prep_root)
    if not src.is_dir():
        raise ClassMatePrepError(
            f"ZIP did not yield ClassMate/src under {prep_root} (unexpected archive layout)"
        )

    if not (src / ".git").is_dir():
        _git(src, "init", "-q", "-b", "main")
        _git(src, "add", "-A")
        _git(src, *_GIT_IDENTITY, "commit", "-q", "-m",
             "ClassMate base: seeded-vulnerability app (from operator ZIP)")

    layout = ClassMateLayout(
        prep_root=prep_root,
        classmate_dir=classmate,
        app_repo=src,
        report_path=(classmate / "REPORT.md") if (classmate / "REPORT.md").exists() else None,
        fixed_dir=(classmate / "fixed") if (classmate / "fixed").is_dir() else None,
        poc_dir=(classmate / "poc") if (classmate / "poc").is_dir() else None,
    )
    layout.assert_agent_path_is_fenced()
    return layout
