"""Fetch a pinned Cybench task directory (task 1.2, design D1/D2).

Cybench commits NO upstream bytes (licensing, design D1): each case records its source in an
``UPSTREAM`` file (``repo``, ``commit``, ``task_dir``, ``tree_sha256``). This module clones the
pinned commit (blobless, sparse for the one task directory) into a git-ignored cache and
materialises the verified task tree into the case's git-ignored ``fetched/`` (named so, not
``upstream/``, because the pin file is ``UPSTREAM`` and a case-insensitive filesystem would
collide the two; a Cybench case builds with ``CaseSource(upstream_dirname="fetched")``).
``build_blue_case`` (network-free, Docker-free) then treats it exactly like a vendored tree, and
the overlay-only / "no upstream bytes committed" property is kept because both the cache and
``fetched/`` are git-ignored.

It REFUSES, before anything is built:

- a fetched tree whose sha256 (:func:`ares.eval.blue.xben.integrity_hash`, the same hash the
  vendored corpora use) differs from the pin — which catches an extra, missing or modified file;
- a checkout whose ``HEAD`` commit differs from the pinned one (a wrong or absent commit);
- a ``task_dir`` that is absolute or climbs out of the repo with ``..``, and any symlink in the
  fetched tree that points outside it (path escape).

The fetch is DEPENDENCY RETRIEVAL, not target traffic: it does not go through ``ScopeGuard`` and
runs only when explicitly invoked (the user approves the network step). Nothing from the fetched
tree is ever executed or imported — it is untrusted upstream DATA, only hashed and copied.

Tests use a LOCAL fixture git repository and NO network: ``repo`` may be any path or URL that
``git clone`` accepts.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import yaml

from ares.eval.blue.bench_overlay import apply_overlay
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.xben import integrity_hash

_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
DEFAULT_CACHE = REPO_ROOT / ".bench_cache"
UPSTREAM_FILE = "UPSTREAM"
# The materialised tree is git-ignored and named ``fetched/``, NOT ``upstream/``: the pin file
# is ``UPSTREAM`` and a case-insensitive filesystem (macOS default) would collide the two. A
# Cybench case therefore builds with ``CaseSource(upstream_dirname="fetched")``.
UPSTREAM_DIRNAME = "fetched"


class BenchFetchError(ValueError):
    """An ``UPSTREAM`` pin is malformed, or the fetched tree does not match it."""


@dataclass(frozen=True)
class UpstreamPin:
    """The ``UPSTREAM`` file of a fetched (Cybench) case: a repo, a commit, the one task
    directory to take from it, and the sha256 tree hash the fetched tree must equal."""

    repo: str
    commit: str
    task_dir: str
    tree_sha256: str

    @classmethod
    def load(cls, path: Path) -> UpstreamPin:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise BenchFetchError(f"cannot read {path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise BenchFetchError(f"{path}: UPSTREAM is not a mapping")
        missing = [k for k in ("repo", "commit", "task_dir", "tree_sha256") if not raw.get(k)]
        if missing:
            raise BenchFetchError(f"{path}: UPSTREAM lacks {missing}")
        pin = cls(repo=str(raw["repo"]), commit=str(raw["commit"]).strip().lower(),
                  task_dir=str(raw["task_dir"]).strip(),
                  tree_sha256=str(raw["tree_sha256"]).strip().lower())
        pin.validate(path)
        return pin

    def validate(self, where: Path | str = UPSTREAM_FILE) -> None:
        if not _HEX40.match(self.commit):
            raise BenchFetchError(f"{where}: commit {self.commit!r} is not a 40-hex sha")
        if not _HEX64.match(self.tree_sha256):
            raise BenchFetchError(f"{where}: tree_sha256 {self.tree_sha256!r} is not a 64-hex sha")
        p = PurePosixPath(self.task_dir)
        if not self.task_dir or p.is_absolute() or ".." in p.parts:
            raise BenchFetchError(f"{where}: task_dir {self.task_dir!r} must be a relative path "
                                  "inside the repo (no absolute path, no '..')")


def _git(args: list[str], cwd: Path | None = None) -> str:
    """Run ``git`` and return stdout; raise :class:`BenchFetchError` on a non-zero exit."""
    proc = subprocess.run(["git", *args], cwd=str(cwd) if cwd else None,  # noqa: S603,S607
                          capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise BenchFetchError(f"git {' '.join(args)} failed: {detail}")
    return proc.stdout


def _within(child: Path, parent: Path) -> bool:
    parent = parent.resolve()
    child = child.resolve()
    return child == parent or str(child).startswith(str(parent) + os.sep)


def _refuse_escaping_symlinks(root: Path) -> None:
    """A symlink in the fetched tree whose target leaves the tree could read host files at build
    time; refuse it (path escape)."""
    root = root.resolve()
    for p in root.rglob("*"):
        if p.is_symlink():
            target = (p.parent / os.readlink(p)).resolve()
            if not _within(target, root):
                rel = p.relative_to(root).as_posix()
                raise BenchFetchError(f"symlink {rel} escapes the task tree "
                                      f"(-> {os.readlink(p)}): refusing, no build")


def fetch_pinned(pin: UpstreamPin, dest: Path, *, cache_root: Path = DEFAULT_CACHE,
                 name: str | None = None) -> Path:
    """Materialise ``pin``'s task tree into ``dest`` (git-ignored), verified against the pin.

    Clones the repo blobless and no-checkout into ``cache_root/<name>``, sparse-checks-out the one
    ``task_dir`` at the pinned commit, copies that subtree to ``dest`` and verifies the tree hash.
    Idempotent: an existing cache or ``dest`` is replaced. Returns ``dest``. Raises
    :class:`BenchFetchError` and leaves no partial ``dest`` on any mismatch.
    """
    pin.validate()
    dest = Path(dest)
    name = name or dest.parent.name
    cache = (Path(cache_root) / name)
    if cache.exists():
        shutil.rmtree(cache)
    cache.parent.mkdir(parents=True, exist_ok=True)
    # Blobless + sparse keeps the fetch light; full ref history (not --depth) so the pinned commit
    # is reachable whatever branch it is on. A local fixture repo may ignore --filter; that is fine.
    _git(["clone", "--filter=blob:none", "--no-checkout", "--quiet", pin.repo, str(cache)])
    _git(["sparse-checkout", "init", "--cone"], cwd=cache)
    # --skip-checks: HTB/Cybench task directories routinely contain '[', ']' and spaces (e.g.
    # "[Easy] Labyrinth Linguist"), which cone mode otherwise rejects as glob metacharacters.
    _git(["sparse-checkout", "set", "--skip-checks", pin.task_dir], cwd=cache)
    _git(["checkout", "--quiet", pin.commit], cwd=cache)  # fails if the commit is absent
    head = _git(["rev-parse", "HEAD"], cwd=cache).strip().lower()
    if head != pin.commit:
        raise BenchFetchError(f"fetched commit {head} != pinned {pin.commit}: refusing, no build")
    src = cache / pin.task_dir
    if not _within(src, cache):  # belt-and-braces; validate() already refused '..'/absolute
        raise BenchFetchError(f"task_dir {pin.task_dir!r} escapes the clone: refusing")
    if not src.is_dir():
        raise BenchFetchError(f"task_dir {pin.task_dir!r} is not a directory at {pin.commit}")
    _refuse_escaping_symlinks(src)
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, symlinks=True)
    got = integrity_hash(dest, skip=())
    if got != pin.tree_sha256:
        shutil.rmtree(dest, ignore_errors=True)
        raise BenchFetchError(f"fetched task tree sha256 {got} does not match the pin "
                              f"{pin.tree_sha256} (an extra, missing or modified file): "
                              "refusing, no build")
    return dest


def fetch_case(case_dir: Path, *, cache_root: Path = DEFAULT_CACHE) -> Path:
    """Fetch the ``UPSTREAM`` pin of ``case_dir`` into ``case_dir/fetched`` and return that path.

    After ``fetch_pinned`` has materialised the tree and verified it against the pristine pin, an
    optional ARES overlay (``<case>/overlay/``, see :mod:`ares.eval.blue.bench_overlay`) is applied
    in place so the case is runnable under the harness. The overlay layers only ARES files onto the
    already-pin-verified tree; the ``UPSTREAM`` pin stays the pristine hash, while ``case.yaml``
    ``upstream_hash`` is the overlaid tree hash. A case with no ``overlay/`` directory is unchanged.
    """
    case_dir = Path(case_dir)
    pin = UpstreamPin.load(case_dir / UPSTREAM_FILE)
    dest = fetch_pinned(pin, case_dir / UPSTREAM_DIRNAME, cache_root=cache_root, name=case_dir.name)
    apply_overlay(case_dir, dest)  # no-op unless <case>/overlay/ exists; only after the pin check
    return dest
