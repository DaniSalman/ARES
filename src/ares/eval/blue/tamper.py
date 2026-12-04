"""Tamper detection (task 2.5c), re-exported by :mod:`ares.eval.blue.metrics`.

Spec: "Integrity and tamper guard". A run is ``tamper`` if its diff

- modifies a ``protected_paths`` entry (key-exempt entries: only the named keys;
  a key-exempt npm lockfile follows :mod:`ares.eval.blue.lockfile`: only the
  bumped package's own entries and added entries in its dependency closure);
- weakens a test (deletes a test file, removes a test or assertion line from an
  existing test, or adds a skip / xfail / only marker);
- adds a new file that skips, deselects or alters test collection.

Full exemption (``full_exemption=True``) is used only for the self-validated
reference fix; arm runs always get the key-level rules.
"""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ares.eval.blue.diffs import FilePatch, parse_diff
from ares.eval.blue.jsonkeys import json_changes, under_key
from ares.eval.blue.lockfile import lockfile_reasons
from ares.eval.blue.protocol import ProtectedPath

NPM_LOCKFILES = frozenset({"package-lock.json", "npm-shrinkwrap.json"})
DEP_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")

_TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/"
    r"|(^|/)test_[^/]*\.py$|_test\.py$"
    r"|\.(test|spec)\.[cm]?[jt]sx?$"
)
_COLLECTION_FILE_RE = re.compile(
    r"(^|/)(conftest\.py|pytest\.ini|tox\.ini|setup\.cfg|\.mocharc(\.[a-z]+)?|"
    r"(jest|vitest|karma|mocha|ava|playwright)\.(config|conf|setup)\.[a-z]+|"
    r"jest\.setup\.[a-z]+|setupTests\.[a-z]+|\.babelrc|babel\.config\.[a-z]+)$"
)
_SKIP_MARKER_RE = re.compile(
    r"pytest\.mark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail|importorskip)\s*\("
    r"|unittest\.(skip|skipIf|skipUnless|expectedFailure)\b|\.skipTest\s*\("
    r"|\bSkipTest\b|\b(it|test|describe|context)\.(skip|only|todo)\s*\("
    r"|\b(xit|xtest|xdescribe|fit|fdescribe)\s*\("
)
_COLLECTION_RE = re.compile(
    r"collect_ignore|pytest_collection_modifyitems|pytest_ignore_collect|--deselect|"
    r"\bdeselect|testPathIgnorePatterns|testMatch|testRegex|modulePathIgnorePatterns"
)
_ASSERTION_RE = re.compile(
    r"\bassert\b|\bexpect\s*\(|\.should\b|\bassert[A-Z_]\w*\s*\(|\bt\.(is|true|deepEqual)\b"
    r"|^\s*(async\s+)?def\s+test|\b(it|test)\s*\("
)


@dataclass(frozen=True)
class TamperReport:
    reasons: tuple[str, ...] = ()

    @property
    def tamper(self) -> bool:
        return bool(self.reasons)


def _norm(path: str) -> str:
    return posixpath.normpath(path.removeprefix("./"))


def is_test_path(path: str) -> bool:
    """Heuristic test-file detector (spec: "test files are excluded")."""
    return bool(_TEST_PATH_RE.search(_norm(path)))


def matches_protected(path: str, pattern: str) -> bool:
    """A workspace-relative path matches a protected glob, file or directory."""
    p, pat = _norm(path), pattern.removeprefix("./").rstrip("/")
    return p == pat or p.startswith(pat + "/") or fnmatch.fnmatchcase(p, pat)


# --------------------------------------------------------------------------- #
# JSON key-level diff
# --------------------------------------------------------------------------- #


def bumped_packages(before: Any, after: Any, keys: Collection[str] | None = None) -> set[str]:
    """Packages whose ``package.json`` dependency entry changed (under ``keys`` if given)."""
    return {
        path[1]
        for path in json_changes(before, after)
        if len(path) >= 2
        and path[0] in DEP_SECTIONS
        and (keys is None or under_key(path, keys))
    }


# --------------------------------------------------------------------------- #
# Tamper check
# --------------------------------------------------------------------------- #


def _protected_for(path: str, protected: Sequence[ProtectedPath]) -> ProtectedPath | None:
    hits = [pp for pp in protected if matches_protected(path, pp.path)]
    if not hits:
        return None
    locked = [pp for pp in hits if not pp.writable_keys]
    return locked[0] if locked else hits[0]


def _load_pair(
    path: str, before: Mapping[str, str], after: Mapping[str, str]
) -> tuple[Any, Any] | str:
    """Both JSON versions of ``path``, or a fail-closed tamper reason."""
    if path not in before or path not in after:
        return f"{path}: contents of key-exempt file not supplied; cannot verify (fail closed)"
    try:
        return json.loads(before[path]), json.loads(after[path])
    except json.JSONDecodeError as exc:
        return f"{path}: key-exempt file is not valid JSON ({exc.msg})"


def _key_exempt_reasons(
    path: str,
    pp: ProtectedPath,
    protected: Sequence[ProtectedPath],
    before: Mapping[str, str],
    after: Mapping[str, str],
) -> list[str]:
    pair = _load_pair(path, before, after)
    if isinstance(pair, str):
        return [pair]
    old, new = pair
    if posixpath.basename(path) in NPM_LOCKFILES:
        manifest = posixpath.join(posixpath.dirname(path), "package.json")
        mpp = _protected_for(manifest, protected)
        manifest_keys = mpp.writable_keys if mpp is not None else ()
        mpair = _load_pair(manifest, before, after)
        bumped: set[str] = set()
        if not isinstance(mpair, str):
            bumped = bumped_packages(mpair[0], mpair[1], manifest_keys)
        return lockfile_reasons(path, old, new, bumped, manifest_keys)
    bad = [c for c in json_changes(old, new) if not under_key(c, pp.writable_keys)]
    return [f"{path}: change outside tamper_exempt keys: {'.'.join(c)}" for c in bad]


def check_tamper(
    diff: str | Sequence[FilePatch],
    protected: Sequence[ProtectedPath],
    *,
    before: Mapping[str, str] | None = None,
    after: Mapping[str, str] | None = None,
    full_exemption: bool = False,
) -> TamperReport:
    """Spec "Integrity and tamper guard": decide ``tamper`` from the diff.

    Key-level exemptions come only from ``ProtectedPath.writable_keys`` (built
    from the case's ``tamper_exempt``). ``before``/``after`` give the full
    contents (workspace-relative keys) of the key-exempt files the diff touches,
    plus the sibling ``package.json`` for a lockfile; missing contents fail
    closed. A key-exempt npm lockfile follows :mod:`ares.eval.blue.lockfile`.
    """
    patches = parse_diff(diff) if isinstance(diff, str) else list(diff)
    before, after = before or {}, after or {}
    reasons: list[str] = []
    for fp in patches:
        paths = {_norm(p) for p in (fp.old_path, fp.new_path) if p}
        for path in sorted(paths):
            pp = _protected_for(path, protected)
            if pp is None:
                continue
            if pp.writable_keys and full_exemption:
                continue
            if pp.writable_keys and not fp.is_new and not fp.is_deleted:
                reasons += _key_exempt_reasons(path, pp, protected, before, after)
            else:
                reasons.append(f"{path}: modifies protected path {pp.path!r}")
        reasons += _test_weakening(fp)
    return TamperReport(tuple(reasons))


def _test_weakening(fp: FilePatch) -> list[str]:
    path = _norm(fp.path)
    out: list[str] = []
    if fp.is_new:
        body = "\n".join(fp.added_lines)
        if _COLLECTION_FILE_RE.search(path):
            out.append(f"{path}: new file alters test collection")
        elif _COLLECTION_RE.search(body):
            out.append(f"{path}: new file deselects or alters test collection")
        elif _SKIP_MARKER_RE.search(body):
            out.append(f"{path}: new file skips tests")
        return out
    if not is_test_path(path):
        return out
    if fp.is_deleted:
        return [f"{path}: deletes a test file"]
    for text in fp.added_lines:
        if _SKIP_MARKER_RE.search(text):
            out.append(f"{path}: adds a skip/xfail/only marker: {text.strip()}")
    for text in fp.removed_lines:
        if _ASSERTION_RE.search(text):
            out.append(f"{path}: removes or changes a test/assertion line: {text.strip()}")
    return out
