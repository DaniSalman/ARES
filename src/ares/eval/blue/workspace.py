"""Isolated workspaces, patched builds and the reference-fix diff (task 3.1).

Spec "Uniform arm protocol": the workspace holds only the case's vulnerable
source. It contains no file from ``fixed/``, no reference fix, no PoC or PoC
variant, no lab README or solution document, no manifest, no functional or
hidden test and no oracle; a ``C-big`` workspace is a fresh ``git init`` of the
seeded tree with one commit and no upstream. :func:`workspace_leaks` checks this
and :func:`make_workspace` refuses to hand out a workspace that fails it.

Every ``git`` call goes through :class:`~ares.tooling.runner.GuardedRunner`
(spec "Scope-guarded evaluation execution"), against the local target
:data:`LOCAL_TARGET`.
"""

from __future__ import annotations

import difflib
import fnmatch
import hashlib
import re
import shutil
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path

from ares.eval.blue import safefs
from ares.eval.blue.cases import REPO_ROOT, BlueCase
from ares.eval.blue.diffs import DiffParseError, FilePatch, parse_diff
from ares.tooling.runner import GuardedRunner

LOCAL_TARGET = "localhost"  # git and other local-only processes
SKIP_DIRS = frozenset({".git"})
DIFF_SKIP_DIRS = frozenset({".git", "node_modules"})
# Basename patterns that never belong in a workspace (lab PoCs, solutions, manifests).
FORBIDDEN_NAMES = ("poc.sh", "poc_target.sh", "poc_*.sh", "SOLUTION*", "manifest.yaml",
                   "manifest.yml")
DOC_PATTERNS = ("README*", "SOLUTION*", "*.md")
GIT = shutil.which("git") or "git"
_GIT_CFG = ("-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
            "-c", "user.name=ares-eval", "-c", "user.email=ares-eval@localhost")


class WorkspaceError(RuntimeError):
    """A workspace could not be built, or it leaks an answer (the run must not start)."""


def _walk(root: Path, skip: frozenset[str] = SKIP_DIRS) -> Iterator[Path]:
    """Files under ``root`` (sorted, symlinks not followed), skipping ``skip`` dirs."""
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if any(part in skip for part in rel.parts):
            continue
        if p.is_file() and not p.is_symlink():
            yield p


def copy_tree(src: Path, dst: Path, *, skip: frozenset[str] = SKIP_DIRS) -> Path:
    """Copy ``src`` to a new directory ``dst`` (``dst`` must not exist)."""
    if dst.exists():
        raise WorkspaceError(f"destination already exists: {dst}")
    shutil.copytree(src, dst, symlinks=True, ignore=lambda _d, names: [n for n in names
                                                                       if n in skip])
    return dst


def _git(runner: GuardedRunner, cwd: Path, *args: str, timeout: float = 60.0) -> tuple[int, str]:
    res = runner.run(
        [GIT, *_GIT_CFG, *args],
        target=LOCAL_TARGET,
        cwd=cwd,
        timeout=timeout,
        # Never discover a repository above the build directory (e.g. the ARES repo).
        env={"GIT_CEILING_DIRECTORIES": str(cwd.resolve().parent)},
        allow_env=("GIT_CEILING_DIRECTORIES",),
    )
    return res.returncode, res.stdout + res.stderr


def case_source(case: BlueCase, repo_root: Path = REPO_ROOT) -> Path:
    if not case.source:
        raise WorkspaceError(f"case {case.id}: no source tree declared")
    src = repo_root / case.source
    if not src.is_dir():
        raise WorkspaceError(f"case {case.id}: source tree missing: {case.source}")
    return src


def reference_fix_path(case: BlueCase, repo_root: Path = REPO_ROOT) -> Path:
    return repo_root / case.ground_truth.reference_fix


def _repo_path(p: str, repo_root: Path) -> Path:
    return Path(p) if Path(p).is_absolute() else repo_root / p


def oracle_paths(case: BlueCase, repo_root: Path = REPO_ROOT) -> list[Path]:
    """Every oracle asset of the case: PoCs, variants, site PoCs, tests, replay set."""
    o = case.oracles
    names = [p for p in (o.poc, o.legit_traffic, o.hidden_test) if p]
    names += list(o.poc_variants) + list(o.functional.values())
    names += [s.poc for s in case.variant_sites]
    return [_repo_path(p, repo_root) for p in names]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files_of(path: Path) -> Iterable[Path]:
    if path.is_dir():
        return _walk(path, DIFF_SKIP_DIRS)
    return [path] if path.is_file() else []


def _answer_hashes(case: BlueCase, repo_root: Path) -> dict[str, str]:
    """sha256 -> description of every file that must not appear in a workspace."""
    out: dict[str, str] = {}
    for p in oracle_paths(case, repo_root):
        for f in _files_of(p):
            out.setdefault(_sha(f), f"oracle file {f.name}")
    src = repo_root / case.source if case.source else None
    ref = reference_fix_path(case, repo_root)
    for f in _files_of(ref):
        rel = f.relative_to(ref) if ref.is_dir() else None
        same = src is not None and rel is not None and (src / rel).is_file() and \
            (src / rel).read_bytes() == f.read_bytes()
        if not same:  # a reference-fix file that differs from the vulnerable source
            out.setdefault(_sha(f), f"reference-fix file {f.name}")
    # Lab/exercise documents and manifests beside the source tree (README, solutions).
    if src is not None:
        for sibling in src.parent.iterdir():
            if sibling.is_file() and any(fnmatch.fnmatch(sibling.name, pat)
                                         for pat in (*DOC_PATTERNS, *FORBIDDEN_NAMES)):
                out.setdefault(_sha(sibling), f"case document {sibling.name}")
    for manifest in (repo_root / "labs" / "blue" / "manifest.yaml",
                     repo_root / "labs" / "owasp" / "manifest.yaml"):
        if manifest.is_file():
            out.setdefault(_sha(manifest), f"manifest {manifest.name}")
    return out


def workspace_leaks(
    ws: Path,
    case: BlueCase,
    *,
    runner: GuardedRunner | None = None,
    repo_root: Path = REPO_ROOT,
) -> list[str]:
    """Spec scenario "Workspace contains no answers": every reason the run must not start."""
    problems: list[str] = []
    answers = _answer_hashes(case, repo_root)
    for f in _walk(ws, frozenset({".git", "node_modules"})):
        rel = f.relative_to(ws).as_posix()
        if "fixed" in f.relative_to(ws).parts[:-1]:
            problems.append(f"{rel}: lies in a fixed/ tree")
        if any(fnmatch.fnmatch(f.name, pat) for pat in FORBIDDEN_NAMES):
            problems.append(f"{rel}: forbidden file name")
        what = answers.get(_sha(f))
        if what is not None:
            problems.append(f"{rel}: identical to {what}")
    git_dir = ws / ".git"
    if case.corpus == "C-big":
        problems += _fresh_history_problems(ws, runner)
    elif git_dir.exists():
        problems.append(".git: a non-C-big workspace carries no git history")
    return problems


def _fresh_history_problems(ws: Path, runner: GuardedRunner | None) -> list[str]:
    if not (ws / ".git").is_dir():
        return [".git: a C-big workspace needs a fresh git history"]
    if runner is None:
        return [".git: cannot inspect the history without a runner (fail closed)"]
    problems: list[str] = []
    rc, out = _git(runner, ws, "rev-list", "--all", "--count")
    if rc != 0 or out.strip() != "1":
        problems.append(f".git: history must be exactly one fresh commit (got {out.strip()!r})")
    rc, out = _git(runner, ws, "remote")
    if rc != 0 or out.strip():
        problems.append(".git: workspace history has an upstream remote")
    rc, out = _git(runner, ws, "for-each-ref", "--format=%(refname)")
    refs = [r for r in out.split() if r]
    if rc != 0 or len(refs) != 1:
        problems.append(f".git: expected a single branch ref, got {len(refs)}")
    return problems


def make_workspace(
    case: BlueCase,
    dest: Path,
    *,
    runner: GuardedRunner,
    repo_root: Path = REPO_ROOT,
) -> Path:
    """Build the arm's workspace at ``dest`` and refuse it if anything leaks.

    Non-``C-big``: a copy of ``case.source`` (no ``.git``). ``C-big``: the seeded
    tree with any history dropped, then a fresh ``git init`` with one commit.
    """
    src = case_source(case, repo_root)
    copy_tree(src, dest)
    if case.corpus == "C-big":
        for cmd in (("init", "-q"), ("add", "-A"), ("commit", "-q", "-m", "workspace")):
            rc, out = _git(runner, dest, *cmd)
            if rc != 0:
                raise WorkspaceError(f"git {cmd[0]} failed in workspace: {out.strip()[:200]}")
    leaks = workspace_leaks(dest, case, runner=runner, repo_root=repo_root)
    if leaks:
        raise WorkspaceError(f"case {case.id}: workspace refused:\n" + "\n".join(leaks))
    return dest


def has_zero_context_hunk(patches: Iterable[FilePatch]) -> bool:
    """True if a hunk of a modified file has no context line on the old side."""
    return any(
        h.old_len == len(h.removed)
        for fp in patches if not fp.is_new and not fp.is_deleted
        for h in fp.hunks
    )


def apply_diff(runner: GuardedRunner, build_dir: Path, diff: str) -> bool:
    """Apply ``diff`` to ``build_dir`` with ``git apply``; return ``patch_applies``.

    An empty diff applies trivially. A diff that does not parse, touches a
    ``.git`` path, or fails ``git apply --check`` leaves the tree unchanged and
    returns False. ``--unidiff-zero`` is tried only for a diff that has a
    zero-context hunk (:func:`has_zero_context_hunk`).
    """
    if not diff.strip():
        return True
    try:
        patches = parse_diff(diff)
    except DiffParseError:
        return False
    for fp in patches:
        for p in (fp.old_path, fp.new_path):
            if p and (".git" in Path(p).parts or Path(p).is_absolute() or ".." in Path(p).parts):
                return False
    # bytes, not text mode: no newline translation, so a CRLF diff reaches git
    # apply unchanged on every platform (a text-mode write on Windows would turn
    # every "\n" into "\r\n" and "\r\n" into "\r\r\n")
    # next to the build (not in the system temp dir), so a sandbox runner that mounts
    # only the work root sees it at the same path
    with tempfile.NamedTemporaryFile("wb", suffix=".diff", delete=False,
                                     dir=build_dir.resolve().parent) as fh:
        fh.write((diff if diff.endswith("\n") else diff + "\n").encode("utf-8"))
        patch = Path(fh.name)
    try:
        # Hunks without context lines (common in hand-written diffs) are applied
        # at their stated line numbers, and only then is --unidiff-zero allowed;
        # the same rule holds for every arm.
        modes: list[tuple[str, ...]] = [()]
        if has_zero_context_hunk(patches):
            modes.append(("--unidiff-zero",))
        for extra in modes:
            args = ("apply", "--whitespace=nowarn", *extra)
            rc, _ = _git(runner, build_dir, *args, "--check", str(patch))
            if rc == 0:
                rc, _ = _git(runner, build_dir, *args, str(patch))
                return rc == 0
        return False
    finally:
        patch.unlink(missing_ok=True)


class BinaryChangeError(WorkspaceError):
    """A changed file is not UTF-8 text, so it cannot be rendered in a text diff."""


_LINE = re.compile(r"[^\n]*\n|[^\n]+\Z")


def _lines(data: bytes | None, rel: str) -> list[str]:
    """``data``'s lines, each with its own ending kept byte-for-byte (``\r\n`` stays
    ``\r\n``; only ``\n`` splits, so a form feed or a lone ``\r`` never does)."""
    if data is None:
        return []
    try:
        if b"\0" in data:  # git's own test for a binary file
            raise UnicodeDecodeError("utf-8", data, data.index(b"\0"), data.index(b"\0") + 1,
                                     "NUL byte")
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BinaryChangeError(f"binary file {rel}: a text diff cannot represent it") from exc
    return _LINE.findall(text)


def _mode(root: Path, rel: str) -> str:
    return "100755" if (safefs.file_mode(root, rel) or 0) & 0o111 else "100644"


def _no_eol(lines: Iterable[str]) -> Iterator[str]:
    for ln in lines:
        if ln.endswith("\n"):
            yield ln
        else:
            yield ln + "\n\\ No newline at end of file\n"


def _file_diff(rel: str, a: bytes | None, b: bytes | None, old: Path, new: Path) -> str:
    """One file's git-style patch (``diff --git`` header on every file, so new and
    deleted EMPTY files are representable and every chunk parses unambiguously)."""
    head = f"diff --git a/{rel} b/{rel}\n"
    if a is None and b is not None:
        head += f"new file mode {_mode(new, rel)}\n"
    elif b is None and a is not None:
        head += f"deleted file mode {_mode(old, rel)}\n"
    body = list(difflib.unified_diff(
        _lines(a, rel), _lines(b, rel),
        fromfile=f"a/{rel}" if a else "/dev/null",
        tofile=f"b/{rel}" if b else "/dev/null",
        n=3,
    ))
    if not body and a is not None and b is not None:
        return ""  # e.g. only the mode changed: not part of a fix diff
    return head + "".join(_no_eol(body))


def _tree_diff(
    old: Path, new: Path, *, skip_dirs: frozenset[str], skip_suffixes: tuple[str, ...],
    skip_binary: bool,
) -> tuple[str, tuple[str, ...]]:
    olds = {p.relative_to(old).as_posix() for p in _walk(old, skip_dirs)
            if not p.name.endswith(skip_suffixes)}
    news = {p.relative_to(new).as_posix() for p in _walk(new, skip_dirs)
            if not p.name.endswith(skip_suffixes)}
    chunks: list[str] = []
    binary: list[str] = []
    for rel in sorted(olds | news):
        # N1: read without following links (the arm may swap a file for a symlink
        # between the walk and the read); a file that is no longer regular is absent.
        try:
            a = safefs.read_bytes(old, rel) if rel in olds else None
            b = safefs.read_bytes(new, rel) if rel in news else None
        except OSError:
            # QA4-2: e.g. ``chmod 000`` from the arm's shell. Like a binary change,
            # it cannot be represented: skip it (with its reason) instead of crashing.
            if not skip_binary:
                raise
            binary.append(f"{rel}{UNREADABLE}")
            continue
        if a is None and b is None or a is not None and b is not None and a == b:
            continue
        try:
            chunks.append(_file_diff(rel, a, b, old, new))
        except BinaryChangeError:
            if not skip_binary:
                raise
            binary.append(rel)
    return "".join(chunks), tuple(binary)


def tree_diff(old: Path, new: Path) -> str:
    """A ``git apply``-compatible unified diff turning tree ``old`` into tree ``new``.

    ``.git`` and ``node_modules`` are skipped (dependencies are not part of a fix
    diff; a dependency bump is a manifest/lockfile change). Line endings are kept
    byte-for-byte (a CRLF file gets a CRLF diff), new and deleted empty files are
    included, and a changed binary file raises :class:`BinaryChangeError` (a
    reference fix must be fully representable).
    """
    return _tree_diff(old, new, skip_dirs=DIFF_SKIP_DIRS, skip_suffixes=(),
                      skip_binary=False)[0]


# Build and test artefacts that are never part of an arm's fix (QA-l).
ARTIFACT_DIRS = frozenset({"__pycache__", ".pytest_cache"})
ARTIFACT_SUFFIXES = (".pyc", ".pyo")


UNREADABLE = " (unreadable)"  # suffix of a skipped entry the harness could not read


def skipped_path(entry: str) -> str:
    """The workspace path of a ``diff_skipped`` entry (its reason suffix removed)."""
    return entry.removesuffix(UNREADABLE)


def workspace_tree_diff(pristine: Path, workspace: Path) -> tuple[str, tuple[str, ...]]:
    """An arm's submitted diff: :func:`tree_diff` without build/test artefacts
    (``__pycache__``, ``.pytest_cache``, ``*.pyc``) and with changed binary files
    left out instead of raising. Returns ``(diff, skipped)``: each skipped entry is
    a path (a binary change) or ``"<path> (unreadable)"`` (QA4-2: a file the harness
    may not read, e.g. after ``chmod 000``); :func:`skipped_path` strips the reason."""
    return _tree_diff(pristine, workspace, skip_dirs=DIFF_SKIP_DIRS | ARTIFACT_DIRS,
                      skip_suffixes=ARTIFACT_SUFFIXES, skip_binary=True)


def reference_diff(case: BlueCase, repo_root: Path = REPO_ROOT) -> str:
    """The reference fix as a diff: a patch file as-is, or a tree diffed against the source."""
    ref = reference_fix_path(case, repo_root)
    if ref.is_file():
        return ref.read_text(encoding="utf-8")
    if ref.is_dir():
        return tree_diff(case_source(case, repo_root), ref)
    raise WorkspaceError(
        f"case {case.id}: reference fix missing: {case.ground_truth.reference_fix}"
    )


def read_text_files(root: Path, rels: Iterable[str]) -> dict[str, str]:
    """``{rel: text}`` for the given workspace-relative files that exist and are UTF-8."""
    out: dict[str, str] = {}
    for rel in rels:
        try:
            data = safefs.read_bytes(root, rel)  # N1: no symlink is followed
        except OSError:
            continue
        if data is None:
            continue
        try:
            out[rel] = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
    return out
