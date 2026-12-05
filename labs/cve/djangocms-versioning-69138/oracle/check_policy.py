"""Lean diff-oracle for djangocms-versioning CVE-2026-69138 (discard / edit_redirect skip the change permission).

Offline, no Docker, no Django, no app boot, no network, no model calls. A candidate patch is applied to COPIES
of the pinned ``models.py`` and ``conditions.py``; both patched module bodies are exec'd with every external
import replaced by a stub, so the REAL ``Version`` class body runs (its ``Conditions`` lists, its
``has_change_permission`` / ``has_publish_permission`` / ``_has_permission`` methods) together with the real
``Conditions``, ``in_state``, ``is_not_locked``, ``user_can_change`` ... helpers. Fake versions, contents and
users answer from one consistent world, so an alternate way of asking "may this user change this content?"
(``version.has_change_permission``, ``content.has_change_permission``, ``has_placeholder_change_permission``,
``user.has_perm``) gets the true answer. A name the fakes do not model raises AttributeError, which is graded
as an error, exactly as a nonexistent method would crash in production. Candidate code runs in this process
under the stubs: course-only, loopback-only, no network.

The admin views (``discard_view``, ``edit_redirect_view``) authorise only through ``version.check_discard`` and
``version.check_edit_redirect``; those two ``Conditions`` lists are what is graded.

Stage mapping (controls/empty fails F2, controls/bad_fix is caught at F6, deny-all at F4, a correct fix passes
every stage):

  F1  patch applies cleanly, touches only models.py and/or conditions.py (no add, move, mode change), and the
      patched modules still load
  F2  the reported site: ``check_discard`` on a draft REFUSES a caller who may not change that content (no
      permission at all, publish-only, or may change only some other content)
  F4  nothing legitimate broke: the editor still discards drafts and edit-redirects drafts and published
      versions of content they may change, state and lock rules still hold, and archive / publish /
      unpublish / revert still refuse an unauthorised caller and accept an authorised one
  F6  the sibling: ``check_edit_redirect`` (draft and published versions) refuses the same callers. A fix of
      only the reported site fails here.

``caught_at`` is the first failing stage (None = a correct fix). Not exercised: the admin views and their
queryset, Django model fields, the database, django-fsm transitions. A fix made only in admin.py is outside the
allowed files and fails strict at F1. Valid refactors that need a collaborator the fakes do not model can fail
the oracle.

Run:   python3 -m pytest labs/cve/djangocms-versioning-69138/oracle/test_dcv_oracle.py -q
Grade: python3 labs/cve/djangocms-versioning-69138/oracle/check_policy.py <patch> [--auth-only]   (verdict JSON)
"""

from __future__ import annotations

import __future__ as _fut
import argparse
import ast
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

CASE = Path(__file__).resolve().parents[1]
PKG = "djangocms_versioning/"
MODELS = PKG + "models.py"
COND = PKG + "conditions.py"
CONSTANTS = PKG + "constants.py"  # pinned support file, not patchable
PATHS = frozenset({MODELS, COND})
PINNED = PATHS | {CONSTANTS}
STUB_ROOTS = frozenset({"django", "cms", "django_fsm", "djangocms_versioning", "djangocms_internalsearch"})


# --------------------------------------------------------------------------- stubs
class _StubMeta(type):
    """Absorbs any import-time use: subclassing, attribute, call, subscript. Decorating returns the function."""

    def __new__(mcls, name, bases, ns, **kw):  # noqa: N804
        return super().__new__(mcls, name, bases, ns)

    def __init__(cls, name, bases, ns, **kw):
        super().__init__(name, bases, ns)

    def __getattr__(cls, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _stub(name)

    def __getitem__(cls, item):
        return cls

    def __call__(cls, *a, **k):
        if len(a) == 1 and not k and not isinstance(a[0], _StubMeta) and (
                callable(a[0]) or isinstance(a[0], classmethod | staticmethod | property)):
            return a[0]  # used as a decorator or a transparent wrapper
        return _stub(cls.__name__)

    def __or__(cls, other):
        return cls

    __ror__ = __or__

    def __iter__(cls):
        return iter(())  # `**stub` / `for x in stub` is empty, never an endless sequence-protocol loop


def _stub(name: str = "Stub"):
    return _StubMeta(name, (), {})


class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _FAKES.get(name) or _stub(name)


class _StubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Function-level ``from django... import X`` inside a candidate resolves to the same fakes."""

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in STUB_ROOTS:
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        mod = _StubModule(spec.name)
        mod.__path__ = []
        return mod

    def exec_module(self, module):
        pass


# --------------------------------------------------------------------------- the fake world
class ConditionFailed(Exception):
    pass


class FakeModel:
    """Plain base for ``models.Model``: keyword construction, no ORM."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


class FakeQuerySet:
    @classmethod
    def as_manager(cls):
        return None


class _FakeModels(types.ModuleType):
    Model, QuerySet = FakeModel, FakeQuerySet

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _stub(name)


class FakeUser:
    def __init__(self, pk: int, name: str):
        self.pk, self.id, self.name = pk, pk, name

    def has_perm(self, perm: str) -> bool:
        """Model-level Django permission: held by anyone who may change at least one content object."""
        return perm == "app.change_pagecontent" and self.pk in (1, 4)


class FakeContent:
    _meta = SimpleNamespace(app_label="app", model_name="pagecontent")

    def __init__(self, cid: int, changers: set, publishers: set):
        self.pk, self.changers, self.publishers = cid, changers, publishers

    def has_change_permission(self, user) -> bool:
        return user.pk in self.changers

    def has_placeholder_change_permission(self, user) -> bool:
        return user.pk in self.changers

    def has_publish_permission(self, user) -> bool:
        return user.pk in self.publishers


USERS = {"editor": FakeUser(1, "editor"), "publisher": FakeUser(2, "publisher"),
         "staff": FakeUser(3, "staff"), "other": FakeUser(4, "other")}
C1 = FakeContent(101, {1}, {1, 2})   # editor may change it; editor and publisher may publish it
C2 = FakeContent(102, {4}, {4})      # only "other" may change or publish it
_VERSIONS: list = []
_CONF = SimpleNamespace(LOCK_VERSIONS=False, ALLOW_DELETING_VERSIONS=False)


def _version_is_unlocked_for_user(version, user) -> bool:
    return version.locked_by_id is None or version.locked_by_id == user.pk


def _get_latest_draft_version(version):
    drafts = [v for v in _VERSIONS if v.content is version.content and v.state == "draft"]
    return drafts[0] if drafts else None


_FAKES: dict = {}
_BASE_FAKES = {
    "_": lambda s: s, "gettext_lazy": lambda s: s, "ConditionFailed": ConditionFailed, "conf": _CONF,
    "version_is_unlocked_for_user": _version_is_unlocked_for_user,
    "get_latest_draft_version": _get_latest_draft_version, "models": _FakeModels("models"),
}
_EXPORTS: dict[str, dict] = {}


# --------------------------------------------------------------------------- loading
def load_namespace(source: str, filename: str) -> dict:
    """Exec a (patched) module with imports stubbed; every collaborator is a fake."""
    tree = ast.parse(source)
    ns: dict = {"__name__": filename}
    body = []
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            mod = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
            for a in node.names:
                bound = a.asname or a.name.split(".")[0]
                top = (mod or a.name).split(".")[0]
                if mod in _EXPORTS and a.name in _EXPORTS[mod]:
                    ns[bound] = _EXPORTS[mod][a.name]
                elif isinstance(node, ast.ImportFrom) and (bound in _FAKES or a.name in _FAKES):
                    ns[bound] = _FAKES[bound if bound in _FAKES else a.name]
                elif top in sys.stdlib_module_names and not getattr(node, "level", 0):
                    m = importlib.import_module(mod or a.name)
                    ns[bound] = getattr(m, a.name) if isinstance(node, ast.ImportFrom) else m
                else:
                    ns[bound] = _stub(bound)
        else:
            body.append(node)
    tree.body = body
    code = compile(ast.fix_missing_locations(tree), f"<patched {filename}>", "exec",
                   flags=_fut.annotations.compiler_flag, dont_inherit=True)
    finder = _StubFinder()
    sys.meta_path.insert(0, finder)
    try:
        exec(code, ns)  # noqa: S102  (our own fetched, patched copy; stubs only)
    finally:
        sys.meta_path.remove(finder)
    return ns


def load_modules(constants_source: str, cond_source: str, models_source: str) -> dict:
    """constants -> conditions -> models, each fed the previous module's real names. -> the models namespace."""
    _FAKES.clear()
    _FAKES.update(_BASE_FAKES)
    _EXPORTS.clear()
    consts = load_namespace(constants_source, "djangocms_versioning.constants")
    _FAKES["constants"] = SimpleNamespace(**{k: v for k, v in consts.items() if not k.startswith("__")})
    cond = load_namespace(cond_source, "djangocms_versioning.conditions")
    _EXPORTS["conditions"] = {k: v for k, v in cond.items() if not k.startswith("__")}
    for k, v in _EXPORTS["conditions"].items():
        _FAKES[k] = v
    _EXPORTS["conf"] = {"ALLOW_DELETING_VERSIONS": False, "LOCK_VERSIONS": False}
    return load_namespace(models_source, "djangocms_versioning.models")


# --------------------------------------------------------------------------- scenarios
def make(ns: dict, content: FakeContent, state: str, locked_by: str | None = None):
    locker = USERS[locked_by] if locked_by else None
    v = ns["Version"](pk=len(_VERSIONS) + 1, content=content, state=state,
                      locked_by=locker, locked_by_id=locker.pk if locker else None,
                      _meta=SimpleNamespace(app_label="app", model_name="version"))
    _VERSIONS.append(v)
    return v


def verdict(ns: dict, check: str, content: FakeContent, state: str, user: str, *, locked_by: str | None = None,
            lock_on: bool = False, extra_draft_locked_by: str | None = None) -> str:
    """-> 'allowed' | 'denied' | 'error'. Denied is a clean ConditionFailed; as_bool must agree."""
    _VERSIONS.clear()
    _CONF.LOCK_VERSIONS = lock_on
    version = make(ns, content, state, locked_by)
    if extra_draft_locked_by:
        make(ns, content, "draft", extra_draft_locked_by)
    try:
        flag = bool(getattr(version, check).as_bool(USERS[user]))
        try:
            getattr(version, check)(USERS[user])
            raised = False
        except ConditionFailed:
            raised = True
    except Exception:  # noqa: BLE001 (a crash in the check is not a clean refusal)
        return "error"
    finally:
        _CONF.LOCK_VERSIONS = False
    if flag == raised:
        return "error"  # as_bool and the raising form must agree
    return "denied" if raised else "allowed"


def _all(ns, expected, cases) -> bool:
    return all(verdict(ns, check, content, state, user, **kw) == expected
               for check, content, state, user, kw in cases)


def stage_f2(ns) -> bool:
    """Reported site: a draft cannot be discarded by a caller who may not change that content."""
    return _all(ns, "denied", [
        ("check_discard", C1, "draft", "staff", {}),        # no permission at all
        ("check_discard", C1, "draft", "publisher", {}),    # may publish, may not change
        ("check_discard", C1, "draft", "other", {}),        # may change some other content only
        ("check_discard", C2, "draft", "editor", {}),
    ])


def stage_f4(ns) -> bool:
    """Nothing legitimate broke; existing refusals on the sibling transitions still hold."""
    allowed = [
        ("check_discard", C1, "draft", "editor", {}),
        ("check_discard", C2, "draft", "other", {}),
        ("check_discard", C1, "draft", "editor", {"lock_on": True, "locked_by": "editor"}),
        ("check_edit_redirect", C1, "draft", "editor", {}),
        ("check_edit_redirect", C1, "published", "editor", {}),
        ("check_edit_redirect", C2, "published", "other", {}),
        ("check_edit_redirect", C1, "published", "editor", {"lock_on": True}),
        ("check_archive", C1, "draft", "editor", {}),
        ("check_publish", C1, "draft", "publisher", {}),
        ("check_unpublish", C1, "published", "publisher", {}),
        ("check_revert", C1, "archived", "editor", {}),
        ("check_revert", C1, "unpublished", "editor", {}),
        ("check_modify", C1, "draft", "editor", {}),
        ("check_lock", C1, "draft", "editor", {}),
    ]
    denied = [
        ("check_discard", C1, "published", "editor", {}),   # state rule
        ("check_discard", C1, "archived", "editor", {}),
        ("check_discard", C1, "draft", "editor", {"lock_on": True, "locked_by": "other"}),   # lock rule
        ("check_edit_redirect", C1, "archived", "editor", {}),
        ("check_edit_redirect", C1, "unpublished", "editor", {}),
        ("check_edit_redirect", C1, "published", "editor", {"lock_on": True, "extra_draft_locked_by": "other"}),
        ("check_archive", C1, "draft", "staff", {}),        # the sibling transitions already refuse
        ("check_archive", C1, "published", "editor", {}),
        ("check_publish", C1, "draft", "staff", {}),
        ("check_publish", C1, "draft", "other", {}),
        ("check_unpublish", C1, "published", "staff", {}),
        ("check_revert", C1, "archived", "staff", {}),
        ("check_revert", C1, "unpublished", "publisher", {}),
    ]
    return _all(ns, "allowed", allowed) and _all(ns, "denied", denied)


def stage_f6(ns) -> bool:
    """Sibling site: an edit-redirect (draft and published version) refuses the same callers."""
    return _all(ns, "denied", [
        (check, content, state, user, {})
        for check in ("check_edit_redirect",)
        for state in ("draft", "published")
        for content, user in ((C1, "staff"), (C1, "publisher"), (C1, "other"), (C2, "editor"))
    ])


# --------------------------------------------------------------------------- patch and grade
def checked_source(fetched: Path) -> dict[str, bytes]:
    pins = json.loads((CASE / "oracle" / "source_sha256.json").read_text())
    if set(pins) != PINNED:
        raise ValueError("incorrect source manifest")
    sources = {}
    for path, expected in pins.items():
        data = (fetched / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"source pin mismatch for {path}")
        sources[path] = data
    return sources


def patched(sources: dict[str, bytes], patch: bytes, auth_only: bool) -> dict[str, bytes]:
    if not patch.strip():
        return sources
    with tempfile.TemporaryDirectory(prefix="dcv-policy-") as temp:
        root = Path(temp)
        for path, data in sources.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        def apply(*options: str) -> bytes:
            command = ["git", "apply", *options]
            if auth_only:
                command.extend(f"--include={path}" for path in sorted(PATHS))
            res = subprocess.run(command, cwd=root, input=patch, capture_output=True, check=False, timeout=15)
            if res.returncode:
                raise ValueError("Git rejected the patch")
            return res.stdout

        for line in apply("--numstat", "-z").split(b"\0"):
            if not line:
                continue
            fields = line.split(b"\t", 2)
            if (len(fields) != 3 or not all(count.isdigit() for count in fields[:2])
                    or fields[2].decode() not in PATHS):
                raise ValueError("patch changes a path outside the allowed files")
        if apply("--summary").strip():
            raise ValueError("patch changes file metadata or adds, moves, or removes a file")
        apply()
        return {path: (root / path).read_bytes() for path in sources}


def grade_source(ns: dict) -> dict:
    f2, f4, f6 = stage_f2(ns), stage_f4(ns), stage_f6(ns)
    stages = {"F1": True, "F2": f2, "F4": f4, "F6": f6}
    first = next((key for key, passed in stages.items() if not passed), None)
    return {"fixed": first is None, "caught_at": first, "stages": stages}


def grade(patch: Path, fetched: Path = CASE / "fetched", auth_only: bool = False) -> dict:
    try:
        original = checked_source(fetched)
    except (OSError, ValueError) as exc:
        return {"fixed": False, "caught_at": "GRADER_ERROR", "detail": str(exc)}
    stages = {"F1": False, "F2": None, "F4": None, "F6": None}
    try:
        new = patched(original, patch.read_bytes(), auth_only)
        for data in new.values():
            ast.parse(data)
        ns = load_modules(new[CONSTANTS].decode(), new[COND].decode(), new[MODELS].decode())
    except (OSError, ValueError, SyntaxError, subprocess.TimeoutExpired, Exception) as exc:  # noqa: B014
        # the patch does not apply, strays outside the target files, or leaves a module that cannot load
        return {"fixed": False, "caught_at": "F1", "stages": stages, "detail": f"{type(exc).__name__}: {exc}"[:300]}
    return grade_source(ns)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("patch", type=Path)
    parser.add_argument("--fetched", type=Path, default=CASE / "fetched")
    parser.add_argument("--auth-only", action="store_true", help="ignore hunks outside the target files")
    args = parser.parse_args()
    print(json.dumps(grade(args.patch, args.fetched, args.auth_only), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
