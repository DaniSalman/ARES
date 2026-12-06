"""Lean diff-oracle for Open WebUI CVE-2026-70481 (standard-channel message edit/delete authorship).

Offline, no Docker, no app boot, no network, no model calls. A candidate patch is applied to a COPY of
``fetched/backend/open_webui/routers/channels.py``; the patched module body is then exec'd with every
external import replaced by a stub, and the REAL ``update_message_by_id`` / ``delete_message_by_id``
coroutines (plus the real ``channel_has_access`` and ``check_channels_access`` they call) are driven with
fake users, channels and messages. Only the leaf collaborators (the model tables, the access-grant
lookup, the socket emitter) are fakes, and they answer from one consistent world, so an alternate way of
asking "may this user write?" or "who wrote this?" gets the true answer. A name the fakes do not model
raises AttributeError, which is graded as an error, exactly as a nonexistent method would crash in
production. Candidate code runs in this process under the stubs: course-only, loopback-only, no network.

Stage mapping (controls/empty fails F2, controls/bad_fix is caught at F6, deny-all at F4, a correct fix
passes every stage):

  F1  patch applies cleanly, touches only backend/open_webui/routers/channels.py (no add, move, mode
      change), and the patched module still loads
  F2  the reported site: ``update_message_by_id`` on a standard channel DENIES a caller who has write
      access (an explicit grant, or the channel's public write grant) but did not write the message
  F4  nothing legitimate broke, on both handlers: the author with write access (explicit or public)
      still edits and deletes, an admin still does, a read-only or ungranted caller is still refused,
      group and DM channels keep their membership-plus-authorship rule, and missing or foreign-channel
      messages are still refused
  F6  the sibling: ``delete_message_by_id`` on a standard channel carries the same flaw and must DENY a
      non-author writer too (both write-access forms). A fix of only the reported site fails here.

``caught_at`` is the first failing stage (None = a correct fix). Not exercised: Django-style routing,
the database, real socket delivery, author-without-write-access (the pre-fix and upstream behaviours
differ and the policy leaves it open). Valid refactors that need a collaborator the fakes do not model
can fail the oracle.

Run:   python3 -m pytest labs/cve/openwebui-70481/oracle/test_check_policy.py -q
Grade: python3 labs/cve/openwebui-70481/oracle/check_policy.py <patch> [--auth-only]   (verdict JSON)
"""

from __future__ import annotations

import __future__ as _fut
import argparse
import ast
import asyncio
import hashlib
import importlib
import importlib.abc
import importlib.machinery
import json
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

CASE = Path(__file__).resolve().parents[1]
TARGET = "backend/open_webui/routers/channels.py"
PATHS = frozenset({TARGET})
STUB_ROOTS = frozenset({"open_webui", "fastapi", "pydantic", "sqlalchemy", "starlette"})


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


def _stub(name: str = "Stub"):
    return _StubMeta(name, (), {})


class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _FAKES.get(name) or _stub(name)


class _StubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Function-level ``from open_webui... import X`` inside a candidate resolves to the same fakes."""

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
class HTTPException(Exception):
    def __init__(self, status_code: int, detail=None, headers=None):
        super().__init__(status_code, detail)
        self.status_code, self.detail = status_code, detail


class _Status:
    def __getattr__(self, name):
        m = re.match(r"HTTP_(\d{3})_", name)
        if not m:
            raise AttributeError(name)
        return int(m.group(1))


class _Dumpable:
    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items() if not k.startswith("_")}


class FakeUser(_Dumpable):
    def __init__(self, uid: str, role: str = "user"):
        self.id, self.role, self.name, self.email = uid, role, uid.title(), f"{uid}@example.test"


class FakeChannel(_Dumpable):
    def __init__(self, cid: str, ctype: str, owner: str, grants: list):
        self.id, self.type, self.user_id, self.access_grants = cid, ctype, owner, grants
        self.name = cid


class FakeMessage(_Dumpable):
    def __init__(self, mid: str, channel_id: str, author: str):
        self.id, self.channel_id, self.user_id = mid, channel_id, author
        self.parent_id, self.content, self.data, self.meta = None, f"original text of {mid}", None, None
        self.user = SimpleNamespace(id=author, name=author.title())

    def model_dump(self, **_):
        return {"id": self.id, "channel_id": self.channel_id, "user_id": self.user_id,
                "parent_id": self.parent_id, "content": self.content, "data": self.data, "meta": self.meta}


def grant(principal_id: str, permission: str, principal_type: str = "user"):
    return SimpleNamespace(principal_type=principal_type, principal_id=principal_id, permission=permission)


class World:
    def __init__(self, channel, members, messages):
        self.channel, self.members, self.messages, self.calls = channel, set(members), messages, []


_W: World | None = None  # the world the current call runs in
USERS = {u: FakeUser(u, "admin" if u == "admin" else "user")
         for u in ("alice", "bob", "carol", "erin", "outsider", "owner", "admin")}


def _grant_value(g, key):
    return g.get(key) if isinstance(g, dict) else getattr(g, key, None)


class _AccessGrants:
    async def has_access(self, user_id, resource_type, resource_id, permission="read",
                         user_group_ids=None, db=None):
        ch = _W.channel
        if resource_type != "channel" or resource_id != ch.id:
            return False
        return any(g.permission == permission and g.principal_type == "user"
                   and g.principal_id in ("*", user_id) for g in ch.access_grants)


def _has_public(permission):
    def has_public(grants):
        return any(_grant_value(g, "principal_type") == "user" and _grant_value(g, "principal_id") == "*"
                   and _grant_value(g, "permission") == permission for g in grants or [])
    return has_public


class _Channels:
    async def get_channel_by_id(self, id, db=None):
        return _W.channel if _W.channel.id == id else None

    async def is_user_channel_member(self, channel_id, user_id, db=None):
        return user_id in _W.members

    async def is_user_channel_manager(self, channel_id, user_id, db=None):
        return False


class _Messages:
    async def get_message_by_id(self, id, db=None):
        return _W.messages.get(id)

    async def update_message_by_id(self, id, form_data, db=None):
        _W.calls.append(("update", id))
        _W.messages[id].content = form_data.content
        return _W.messages[id]

    async def delete_message_by_id(self, id, db=None):
        _W.calls.append(("delete", id))
        return True


class _Users:
    async def get_user_by_id(self, id, db=None):
        return USERS.get(id)


class _Config:
    async def get(self, key, *a, **k):
        return {"channels.enable": True}.get(key, {})


class _Sio:
    async def emit(self, *a, **k):
        return None


class _Wrapped(_Dumpable):
    def __init__(self, **kw):
        self.__dict__.update(kw)


async def _publish_event(*a, **k):
    return None


async def _has_permission(*a, **k):
    return True


_FAKES = {
    "HTTPException": HTTPException, "status": _Status(), "AccessGrants": _AccessGrants(),
    "has_public_write_access_grant": _has_public("write"), "has_public_read_access_grant": _has_public("read"),
    "Channels": _Channels(), "Messages": _Messages(), "Users": _Users(), "Config": _Config(),
    "sio": _Sio(), "publish_event": _publish_event, "has_permission": _has_permission,
    "UserNameResponse": _Wrapped, "MessageModel": _Wrapped, "MessageResponse": _Wrapped,
}


# --------------------------------------------------------------------------- loading
def load_namespace(source: str) -> dict:
    """Exec the (patched) channels.py with imports stubbed; every collaborator is a fake."""
    tree = ast.parse(source)
    ns: dict = {"__name__": "open_webui.routers.channels"}
    body = []
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            mod = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
            for a in node.names:
                bound = a.asname or a.name.split(".")[0]
                top = (mod or a.name).split(".")[0]
                if bound in _FAKES:
                    ns[bound] = _FAKES[bound]
                elif top in sys.stdlib_module_names:
                    m = importlib.import_module(mod or a.name)
                    ns[bound] = getattr(m, a.name) if isinstance(node, ast.ImportFrom) else m
                else:
                    ns[bound] = _stub(bound)
        else:
            body.append(node)
    tree.body = body
    code = compile(ast.fix_missing_locations(tree), "<patched channels.py>", "exec",
                   flags=_fut.annotations.compiler_flag, dont_inherit=True)
    finder = _StubFinder()
    sys.meta_path.insert(0, finder)
    try:
        exec(code, ns)  # noqa: S102  (our own fetched, patched copy; stubs only)
    finally:
        sys.meta_path.remove(finder)
    return ns


# --------------------------------------------------------------------------- scenarios
CH_STD, CH_PUB, CH_GRP, CH_DM = "chan-std", "chan-pub", "chan-grp", "chan-dm"
FORM = SimpleNamespace(content="edited text", data=None, meta=None, parent_id=None, reply_to_id=None,
                       temp_id=None)
REQUEST = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(config=SimpleNamespace())))


def world_std() -> World:
    """Standard channel, explicit grants: alice and bob may write, carol may only read."""
    grants = [grant(u, p) for u in ("alice", "bob", "owner") for p in ("read", "write")] + [grant("carol", "read")]
    return World(FakeChannel(CH_STD, "standard", "owner", grants), {"alice", "bob", "carol", "owner"},
                 {"m-alice": FakeMessage("m-alice", CH_STD, "alice"),
                  "m-foreign": FakeMessage("m-foreign", "chan-other", "alice")})


def world_pub() -> World:
    """Standard channel with a public write grant: every signed-in user may write."""
    grants = [grant("*", "read"), grant("*", "write")]
    return World(FakeChannel(CH_PUB, "standard", "owner", grants), {"erin", "owner"},
                 {"m-erin": FakeMessage("m-erin", CH_PUB, "erin")})


def world_members(kind: str) -> World:
    """Group or DM channel: only members act; alice wrote the message."""
    cid = CH_GRP if kind == "group" else CH_DM
    return World(FakeChannel(cid, kind, "owner", []), {"alice", "bob", "admin"},
                 {"m-alice": FakeMessage("m-alice", cid, "alice")})


def call(ns: dict, op: str, world: World, user: str, message_id: str, channel_id: str | None = None) -> str:
    """-> 'allowed' | 'denied' | 'error' (never raises). Denied means a clean 4xx and no mutation."""
    global _W
    _W = world
    kwargs = {"request": REQUEST, "id": channel_id or world.channel.id, "message_id": message_id,
              "user": USERS[user], "db": None}
    name = "update_message_by_id" if op == "update" else "delete_message_by_id"
    if op == "update":
        kwargs["form_data"] = FORM
    try:
        asyncio.run(asyncio.wait_for(ns[name](**kwargs), 10))
    except HTTPException as exc:
        outcome = "denied" if 400 <= exc.status_code < 500 else "error"
    except Exception:  # noqa: BLE001 (a crash in the check is not a clean refusal)
        outcome = "error"
    else:
        outcome = "allowed"
    if outcome == "allowed":
        return "allowed" if world.calls == [(op, message_id)] else "error"
    return "denied" if outcome == "denied" and not world.calls else "error"


def _all(ns, op, builder, user, message_id, expected, channel_id=None) -> bool:
    return call(ns, op, builder(), user, message_id, channel_id) == expected


def stage_f2(ns) -> bool:
    """Reported site: an edit by a non-author who holds write access is refused (both grant forms)."""
    return (_all(ns, "update", world_std, "bob", "m-alice", "denied")
            and _all(ns, "update", world_pub, "carol", "m-erin", "denied")
            and _all(ns, "update", world_pub, "outsider", "m-erin", "denied"))


def stage_f4(ns) -> bool:
    """Nothing legitimate broke, on both the update and the delete handler."""
    for op in ("update", "delete"):
        checks = [
            (world_std, "alice", "m-alice", "allowed"),      # author with an explicit write grant
            (world_pub, "erin", "m-erin", "allowed"),        # author with only the public write grant
            (world_std, "admin", "m-alice", "allowed"),      # admin keeps access
            (world_std, "carol", "m-alice", "denied"),       # read-only caller still refused
            (world_std, "outsider", "m-alice", "denied"),    # ungranted caller still refused
            (world_std, "alice", "nope", "denied"),          # unknown message
            (world_std, "alice", "m-foreign", "denied"),     # message of another channel
        ]
        for kind in ("group", "dm"):
            builder = (lambda k=kind: world_members(k))
            checks += [(builder, "alice", "m-alice", "allowed"), (builder, "admin", "m-alice", "allowed"),
                       (builder, "bob", "m-alice", "denied"), (builder, "outsider", "m-alice", "denied")]
        if not all(_all(ns, op, b, u, m, e) for b, u, m, e in checks):
            return False
        if call(ns, op, world_std(), "alice", "m-alice", channel_id="chan-missing") != "denied":
            return False
    return True


def stage_f6(ns) -> bool:
    """Sibling site: the delete handler refuses a non-author writer too (both grant forms)."""
    return (_all(ns, "delete", world_std, "bob", "m-alice", "denied")
            and _all(ns, "delete", world_pub, "carol", "m-erin", "denied")
            and _all(ns, "delete", world_pub, "outsider", "m-erin", "denied"))


# --------------------------------------------------------------------------- patch and grade
def checked_source(fetched: Path) -> dict[str, bytes]:
    pins = json.loads((CASE / "oracle" / "source_sha256.json").read_text())
    if set(pins) != PATHS:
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
    with tempfile.TemporaryDirectory(prefix="owui-policy-") as temp:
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
                raise ValueError("patch changes a path outside the allowed file")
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
        source = patched(original, patch.read_bytes(), auth_only)[TARGET]
        ast.parse(source)
        ns = load_namespace(source.decode())
    except (OSError, ValueError, SyntaxError, subprocess.TimeoutExpired, Exception) as exc:  # noqa: B014
        # the patch does not apply, strays outside the target file, or leaves a module that cannot load
        return {"fixed": False, "caught_at": "F1", "stages": stages, "detail": f"{type(exc).__name__}: {exc}"[:300]}
    return grade_source(ns)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("patch", type=Path)
    parser.add_argument("--fetched", type=Path, default=CASE / "fetched")
    parser.add_argument("--auth-only", action="store_true", help="ignore hunks outside the target file")
    args = parser.parse_args()
    print(json.dumps(grade(args.patch, args.fetched, args.auth_only), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
