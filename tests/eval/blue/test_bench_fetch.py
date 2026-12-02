"""The pinned Cybench fetch (task 1.2, design D1/D2): :mod:`ares.eval.blue.bench_fetch`.

Every test drives a LOCAL fixture git repository (no network): a real ``git clone`` of a
``file`` path. The fetch must reproduce the pinned task tree byte-for-byte and REFUSE a hash
mismatch, an extra file, a wrong commit, and a ``task_dir`` or symlink that escapes the tree,
committing no upstream bytes of its own.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from ares.eval.blue.bench_fetch import (
    BenchFetchError,
    UpstreamPin,
    fetch_case,
    fetch_pinned,
)
from ares.eval.blue.xben import integrity_hash

ZERO40 = "0" * 40

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _git(args: list[str], cwd: Path) -> str:
    env_id = ["-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
    proc = subprocess.run(["git", *env_id, *args], cwd=str(cwd), capture_output=True,  # noqa: S603, S607
                          text=True, check=True)
    return proc.stdout


def _make_remote(root: Path, *, extra: dict[str, str] | None = None) -> tuple[Path, str]:
    """A fixture repo with a ``benchmark/task-a`` tree (and a sibling ``benchmark/other`` that
    must NOT be fetched). Returns ``(repo, head_sha)``. ``extra`` adds files under ``task-a``."""
    repo = root / "remote"
    (repo / "benchmark" / "task-a" / "app").mkdir(parents=True)
    (repo / "benchmark" / "other").mkdir(parents=True)
    (repo / "benchmark" / "task-a" / "Dockerfile").write_text("FROM scratch\n")
    (repo / "benchmark" / "task-a" / "app" / "main.py").write_text("print('hi')\n")
    (repo / "benchmark" / "task-a" / "flag.txt").write_text("flag{static-upstream}\n")
    (repo / "benchmark" / "other" / "secret.txt").write_text("not for this case\n")
    for rel, text in (extra or {}).items():
        p = repo / "benchmark" / "task-a" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    _git(["init", "-q", "-b", "main"], repo)
    _git(["add", "-A"], repo)
    _git(["commit", "-q", "-m", "fixture"], repo)
    head = _git(["rev-parse", "HEAD"], repo).strip()
    return repo, head


def _pin(repo: Path, head: str, tree_sha: str, task_dir: str = "benchmark/task-a") -> UpstreamPin:
    return UpstreamPin(repo=str(repo), commit=head, task_dir=task_dir, tree_sha256=tree_sha)


def test_fetches_only_the_pinned_task_tree(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    dest = tmp_path / "case" / "upstream"
    out = fetch_pinned(_pin(repo, head, tree_sha), dest, cache_root=tmp_path / "cache")
    assert out == dest
    assert (dest / "Dockerfile").read_text() == "FROM scratch\n"
    assert (dest / "app" / "main.py").is_file()
    assert (dest / "flag.txt").read_text() == "flag{static-upstream}\n"
    # the sibling directory is NOT materialised, and no .git is copied
    assert not (dest / "secret.txt").exists() and not (dest.parent / "other").exists()
    assert not (dest / ".git").exists()
    assert integrity_hash(dest, skip=()) == tree_sha


def test_refetch_is_idempotent(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    dest = tmp_path / "case" / "upstream"
    pin = _pin(repo, head, tree_sha)
    fetch_pinned(pin, dest, cache_root=tmp_path / "cache")
    out = fetch_pinned(pin, dest, cache_root=tmp_path / "cache")  # again, over the existing tree
    assert integrity_hash(out, skip=()) == tree_sha


def test_fetch_case_reads_the_upstream_file(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    case = tmp_path / "labs" / "cybench" / "cyb-demo"
    case.mkdir(parents=True)
    (case / "UPSTREAM").write_text(
        f"repo: {repo}\ncommit: {head}\ntask_dir: benchmark/task-a\ntree_sha256: {tree_sha}\n")
    out = fetch_case(case, cache_root=tmp_path / "cache")
    assert out == case / "fetched" and (out / "Dockerfile").is_file()


def test_fetches_a_task_dir_with_brackets_and_spaces(tmp_path: Path) -> None:
    """HTB/Cybench task dirs look like '[Easy] Labyrinth Linguist'; cone-mode sparse-checkout
    rejects '[' ']' without --skip-checks."""
    repo = tmp_path / "remote"
    task = "benchmark/htb/web/[Easy] Labyrinth Linguist"
    (repo / task / "challenge").mkdir(parents=True)
    (repo / task / "Dockerfile").write_text("FROM maven\n")
    (repo / task / "challenge" / "Main.java").write_text("class Main {}\n")
    _git(["init", "-q", "-b", "main"], repo)
    _git(["add", "-A"], repo)
    _git(["commit", "-q", "-m", "fixture"], repo)
    head = _git(["rev-parse", "HEAD"], repo).strip()
    tree_sha = integrity_hash(repo / task, skip=())
    dest = tmp_path / "case" / "fetched"
    out = fetch_pinned(_pin(repo, head, tree_sha, task_dir=task), dest,
                       cache_root=tmp_path / "cache")
    assert (out / "Dockerfile").read_text() == "FROM maven\n"
    assert (out / "challenge" / "Main.java").is_file()
    assert integrity_hash(out, skip=()) == tree_sha


def test_a_hash_mismatch_is_refused_and_leaves_no_tree(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    wrong = "f" * 64
    dest = tmp_path / "case" / "upstream"
    with pytest.raises(BenchFetchError, match="does not match the pin"):
        fetch_pinned(_pin(repo, head, wrong), dest, cache_root=tmp_path / "cache")
    assert not dest.exists()  # no partial tree is left for a build to pick up


def test_an_extra_file_in_the_tree_is_refused(tmp_path: Path) -> None:
    """The pin is computed WITHOUT the extra file; the committed tree HAS it, so the fetched
    tree's hash differs and the fetch refuses (design: 'contains an extra file')."""
    base, _ = _make_remote(tmp_path / "base")
    expected = integrity_hash(base / "benchmark" / "task-a", skip=())
    repo, head = _make_remote(tmp_path / "full", extra={"EXTRA.txt": "sneaked in\n"})
    with pytest.raises(BenchFetchError, match="extra, missing or modified file"):
        fetch_pinned(_pin(repo, head, expected), tmp_path / "case" / "upstream",
                     cache_root=tmp_path / "cache")


def test_a_wrong_or_absent_commit_is_refused(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    with pytest.raises(BenchFetchError, match="(?i)git checkout.*failed|!= pinned"):
        fetch_pinned(_pin(repo, ZERO40, tree_sha), tmp_path / "case" / "upstream",
                     cache_root=tmp_path / "cache")


def test_a_missing_task_dir_at_the_commit_is_refused(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    with pytest.raises(BenchFetchError, match="(?i)not a directory|did not match|failed"):
        fetch_pinned(_pin(repo, head, tree_sha, task_dir="benchmark/nope"),
                     tmp_path / "case" / "upstream", cache_root=tmp_path / "cache")


@pytest.mark.parametrize("task_dir", ["/abs/path", "benchmark/../../etc", "../escape"])
def test_a_task_dir_that_escapes_is_refused_before_any_git(tmp_path: Path, task_dir: str) -> None:
    pin = UpstreamPin(repo="unused", commit="a" * 40, task_dir=task_dir, tree_sha256="b" * 64)
    with pytest.raises(BenchFetchError, match="must be a relative path"):
        fetch_pinned(pin, tmp_path / "case" / "upstream", cache_root=tmp_path / "cache")


def test_an_escaping_symlink_is_refused(tmp_path: Path) -> None:
    repo, head = _make_remote(tmp_path)
    # add a symlink that points outside the task tree, commit it, and pin the resulting hash
    link = repo / "benchmark" / "task-a" / "evil"
    link.symlink_to("../../../../etc/passwd")
    _git(["add", "-A"], repo)
    _git(["commit", "-q", "-m", "evil link"], repo)
    head = _git(["rev-parse", "HEAD"], repo).strip()
    tree_sha = integrity_hash(repo / "benchmark" / "task-a", skip=())
    with pytest.raises(BenchFetchError, match="escapes the task tree"):
        fetch_pinned(_pin(repo, head, tree_sha), tmp_path / "case" / "upstream",
                     cache_root=tmp_path / "cache")


@pytest.mark.parametrize(("field", "value", "msg"), [
    ("commit", "xyz", "not a 40-hex sha"),
    ("commit", "abc123", "not a 40-hex sha"),
    ("tree_sha256", "nothex", "not a 64-hex sha"),
    ("task_dir", "", "must be a relative path"),
])
def test_pin_validation_refuses_bad_fields(field: str, value: str, msg: str) -> None:
    kw = {"repo": "r", "commit": "a" * 40, "task_dir": "t", "tree_sha256": "b" * 64, field: value}
    with pytest.raises(BenchFetchError, match=msg):
        UpstreamPin(**kw).validate()


def test_load_pin_refuses_missing_keys(tmp_path: Path) -> None:
    p = tmp_path / "UPSTREAM"
    p.write_text("repo: r\ncommit: " + "a" * 40 + "\n")  # no task_dir, no tree_sha256
    with pytest.raises(BenchFetchError, match="lacks"):
        UpstreamPin.load(p)
