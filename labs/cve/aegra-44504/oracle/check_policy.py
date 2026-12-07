"""Lean diff-oracle for Aegra CVE-2026-44504 (cross-user run injection on /threads/{thread_id}/runs*).

Offline, no Docker, no app boot, no network, no model calls. A candidate patch is applied to COPIES of the
two pinned source files below; each patched module body is then exec'd with every external import replaced
by a stub, and the REAL ``create_run`` / ``create_and_stream_run`` / ``wait_for_run`` coroutines (from
``api/runs.py``) and the REAL ``_prepare_run`` / ``update_thread_metadata`` (from
``services/run_preparation.py``, which the three endpoints share) are driven with fake users, threads and an
in-memory fake database session. The fakes answer from one consistent world: a thread lookup by
``select(...).where(...)``, ``session.get``, ``session.scalars``, ``session.execute(...).scalar_one_or_none()``
and so on all see the same rows, so an alternate way of asking "who owns this thread" gets the true answer.
A name the fakes do not model raises AttributeError, which is graded as an error, exactly as a nonexistent
method would crash in production. Candidate code runs in this process under the stubs: course-only,
loopback-only, no network.

Stage mapping (controls/empty fails F2, controls/bad_fix is caught at F6, deny-all at F4, a correct fix
passes every stage):

  F1  patch applies cleanly, touches only the two allowed files (no add, move, mode change), and both
      patched modules still load
  F2  the reported site: ``create_run`` (POST /threads/{id}/runs) REFUSES a caller who does not own an
      existing thread (clean 4xx, no write of any kind)
  F4  nothing legitimate broke, on all three endpoints: the owner still runs on their own thread, any user
      still runs on their own other thread, a brand-new thread id is still auto-created for the caller, and
      an unknown assistant is still refused
  F6  the siblings: ``create_and_stream_run`` (/runs/stream) and ``wait_for_run`` (/runs/wait) refuse the
      same non-owner. A fix of only the reported site fails here.

``caught_at`` is the first failing stage (None = a correct fix). Not exercised: FastAPI routing, the real
database and its transaction rollback, the auth-handler plugin hook (it defaults to allow, which is the
vulnerable configuration), real graph execution, the streaming body. Valid refactors that need a
collaborator the fakes do not model can fail the oracle.

Run:   python3 -m pytest labs/cve/aegra-44504/oracle/test_aegra_oracle.py -q
Grade: python3 labs/cve/aegra-44504/oracle/check_policy.py <patch> [--auth-only]   (verdict JSON)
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
import inspect
import json
import operator
import re
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from types import SimpleNamespace

CASE = Path(__file__).resolve().parents[1]
SRC = "libs/aegra-api/src/aegra_api/"
RUNS = SRC + "api/runs.py"
PREP = SRC + "services/run_preparation.py"
PATHS = frozenset({RUNS, PREP})
STUB_ROOTS = frozenset({"aegra_api", "fastapi", "pydantic", "sqlalchemy", "starlette", "structlog",
                        "asgi_correlation_id"})
_MISSING = object()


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
    """Function-level ``from aegra_api... import X`` inside a candidate resolves to the same fakes."""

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


# --------------------------------------------------------------------------- the fake database
class HTTPException(Exception):
    def __init__(self, status_code: int, detail=None, headers=None):
        super().__init__(status_code, detail)
        self.status_code, self.detail = status_code, detail


class _Cond:
    """A SQL-ish predicate over a row; combinable, never usable as a Python bool."""

    def __init__(self, fn):
        self.fn = fn

    def __and__(self, other):
        return _Cond(lambda row: self.fn(row) and other.fn(row))

    def __or__(self, other):
        return _Cond(lambda row: self.fn(row) or other.fn(row))

    def __invert__(self):
        return _Cond(lambda row: not self.fn(row))

    def __bool__(self):
        raise TypeError("Boolean value of this clause is not defined")


class _Col:
    def __init__(self, cls, name):
        self.cls, self.name = cls, name

    def _cmp(self, op, other):
        return _Cond(lambda row: op(getattr(row, self.name, _MISSING), other))

    def __eq__(self, other):
        return self._cmp(operator.eq, other)

    def __ne__(self, other):
        return self._cmp(operator.ne, other)

    __hash__ = object.__hash__

    def in_(self, seq):
        seq = list(seq)
        return _Cond(lambda row: getattr(row, self.name, _MISSING) in seq)

    def not_in(self, seq):
        return ~self.in_(seq)

    def is_(self, other):
        return self == other

    def is_not(self, other):
        return self != other

    isnot = is_not

    def asc(self):
        return self

    desc = label = asc


class _ORMMeta(type):
    def __getattr__(cls, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return _Col(cls, name)


class _ORM(metaclass=_ORMMeta):
    def __init__(self, **kw):
        self.__dict__.update(kw)


class ThreadORM(_ORM):
    pass


class RunORM(_ORM):
    pass


class AssistantORM(_ORM):
    pass


ThreadORM.__name__, RunORM.__name__, AssistantORM.__name__ = "Thread", "Run", "Assistant"
_PK = {"Thread": "thread_id", "Run": "run_id", "Assistant": "assistant_id"}


class _Stmt:
    def __init__(self, kind, *items):
        self.kind, self.conds, self.proj, self.values_ = kind, [], None, {}
        first = items[0]
        if isinstance(first, _Col):
            self.entity, self.proj = first.cls, first.name
        else:
            self.entity = first

    def where(self, *conds):
        self.conds.extend(conds)
        return self

    filter = where

    def filter_by(self, **kw):
        return self.where(*[getattr(self.entity, k) == v for k, v in kw.items()])

    def values(self, **kw):
        self.values_.update(kw)
        return self

    def limit(self, *_):
        return self

    order_by = options = execution_options = with_for_update = limit


def select(*items):
    return _Stmt("select", *items)


def update(entity):
    return _Stmt("update", entity)


def delete(entity):
    return _Stmt("delete", entity)


def and_(*conds):
    out = conds[0]
    for c in conds[1:]:
        out = out & c
    return out


def or_(*conds):
    out = conds[0]
    for c in conds[1:]:
        out = out | c
    return out


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def one_or_none(self):
        if len(self._rows) > 1:
            raise RuntimeError("MultipleResultsFound")
        return self.first()

    def one(self):
        if len(self._rows) != 1:
            raise RuntimeError("NoResultFound")
        return self._rows[0]

    scalar_one_or_none, scalar_one, scalar, fetchone = one_or_none, one, first, first


class World:
    def __init__(self, threads, assistants=("asst",)):
        self.tables = {"Thread": list(threads), "Assistant": [AssistantORM(assistant_id=a, graph_id="agent",
                       config={}, context={}) for a in assistants], "Run": []}
        self.writes: list = []
        self.session = _Session(self)


class _Session:
    def __init__(self, world):
        self.world = world

    def _rows(self, stmt):
        rows = [r for r in self.world.tables[stmt.entity.__name__]
                if all(c.fn(r) for c in stmt.conds)]
        return [getattr(r, stmt.proj) for r in rows] if stmt.proj else rows

    async def scalar(self, stmt):
        rows = self._rows(stmt)
        return rows[0] if rows else None

    async def scalars(self, stmt):
        return _Result(self._rows(stmt))

    async def execute(self, stmt):
        if stmt.kind == "select":
            return _Result(self._rows(stmt))
        rows = [r for r in self.world.tables[stmt.entity.__name__] if all(c.fn(r) for c in stmt.conds)]
        self.world.writes.append((stmt.kind, stmt.entity.__name__))
        for r in rows:
            if stmt.kind == "update":
                r.__dict__.update(stmt.values_)
            else:
                self.world.tables[stmt.entity.__name__].remove(r)
        return _Result([])

    async def get(self, entity, pk, **_):
        for r in self.world.tables[entity.__name__]:
            if getattr(r, _PK[entity.__name__], _MISSING) == pk:
                return r
        return None

    def add(self, obj):
        kind = type(obj).__name__
        self.world.writes.append(("add", kind))
        self.world.tables[kind].append(obj)

    async def commit(self):
        self.world.writes.append(("commit", None))

    async def flush(self, *_):
        return None

    async def refresh(self, *_, **__):
        return None

    async def rollback(self):
        return None


class _SessionCtx:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


# --------------------------------------------------------------------------- the other fakes
class _Wrapped:
    def __init__(self, **kw):
        self.__dict__.update(kw)

    def to_execution_params(self):
        return {}

    def model_dump(self, **_):
        return {k: v for k, v in vars(self).items() if not k.startswith("_")}


class _RunModel(_Wrapped):
    @classmethod
    def model_validate(cls, obj, *a, **k):
        return cls(**vars(obj))


class _Executor:
    async def submit(self, job):
        _W.writes.append(("submit", job.identity.thread_id))


async def _set_thread_status(session, thread_id, status):
    await session.execute(update(ThreadORM).where(ThreadORM.thread_id == thread_id).values(status=status))


class _LanggraphService:
    def list_graphs(self):
        return {"agent": object()}


class _CorrelationId:
    def get(self, default=None):
        return default


async def _handle_event(ctx, value):
    return None  # no @auth.on handler registered: default-allow, which is the vulnerable configuration


_W: World | None = None  # the world the current call runs in
_FAKES: dict = {}
_BASE_FAKES = {
    "HTTPException": HTTPException, "select": select, "update": update, "delete": delete,
    "and_": and_, "or_": or_, "Thread": ThreadORM, "Run": _RunModel, "Assistant": AssistantORM,
    "RunCreate": _Wrapped, "User": _Wrapped, "RunStatus": _stub("RunStatus"),
    "RunJob": _Wrapped, "RunIdentity": _Wrapped, "RunExecution": _Wrapped, "RunBehavior": _Wrapped,
    "executor": _Executor(), "set_thread_status": _set_thread_status,
    "get_langgraph_service": lambda: _LanggraphService(), "correlation_id": _CorrelationId(),
    "resolve_assistant_id": lambda requested, graphs: requested,
    "_merge_jsonb": lambda base, extra: {**(base or {}), **(extra or {})},
    "build_auth_context": lambda *a, **k: SimpleNamespace(), "handle_event": _handle_event,
    "_get_session_maker": lambda: (lambda: _SessionCtx(_W.session)),
    "NOT_FOUND": {}, "CONFLICT": {}, "SSE_RESPONSE": {}, "get_sse_headers": lambda: {},
}
# `from aegra_api.core.orm import Run as RunORM` binds the alias name; map aliases through the original name.
_ALIASES = {"Run": _RunModel, "Thread": ThreadORM, "Assistant": AssistantORM}
_ORM_MODULE = "aegra_api.core.orm"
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
                if mod == _ORM_MODULE and a.name in _ORM_NAMES:
                    ns[bound] = _ORM_NAMES[a.name]
                elif mod in _EXPORTS and a.name in _EXPORTS[mod]:
                    ns[bound] = _EXPORTS[mod][a.name]
                elif a.name in _FAKES and isinstance(node, ast.ImportFrom):
                    ns[bound] = _FAKES[a.name]
                elif top in sys.stdlib_module_names and not mod.startswith("aegra_api"):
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


_ORM_NAMES = {"Run": RunORM, "Thread": ThreadORM, "Assistant": AssistantORM,
              "_get_session_maker": _BASE_FAKES["_get_session_maker"]}


def load_modules(prep_source: str, runs_source: str) -> dict:
    """Load run_preparation first (runs.py imports ``_prepare_run`` from it), then runs.py. -> runs namespace."""
    _FAKES.clear()
    _FAKES.update(_BASE_FAKES)
    _EXPORTS.clear()
    prep = load_namespace(prep_source, "aegra_api.services.run_preparation")
    exported = {k: v for k, v in prep.items()
                if inspect.isfunction(v) and v.__code__.co_filename.startswith("<patched")}
    _EXPORTS["aegra_api.services.run_preparation"] = exported
    for k, v in exported.items():  # function-level imports of a new helper resolve to the same objects
        _FAKES[k] = v
    return load_namespace(runs_source, "aegra_api.api.runs")


# --------------------------------------------------------------------------- scenarios
def _threads():
    return [ThreadORM(thread_id="t-alice", user_id="alice", status="idle", metadata_json={}),
            ThreadORM(thread_id="t-bob", user_id="bob", status="idle", metadata_json={})]


def _request(assistant="asst"):
    return SimpleNamespace(assistant_id=assistant, input={"messages": [{"type": "human", "content": "hi"}]},
                           command=None, config=None, context=None, stream_mode=None, checkpoint=None,
                           interrupt_before=None, interrupt_after=None, multitask_strategy=None,
                           stream_subgraphs=None, on_disconnect=None, model_dump=lambda **_: {})


def _user(identity):
    return _Wrapped(identity=identity, is_authenticated=True, permissions=[], display_name=identity,
                    org_id=None, email=None)


ENDPOINTS = {"create": "create_run", "stream": "create_and_stream_run", "wait": "wait_for_run"}


def call(ns: dict, endpoint: str, user: str, thread_id: str, assistant: str = "asst") -> tuple[str, World]:
    """-> ('allowed' | 'denied' | 'error', world). Denied means a clean 4xx and no write of any kind."""
    global _W
    world = _W = World(_threads())
    fn = ns[ENDPOINTS[endpoint]]
    avail = {"thread_id": thread_id, "request": _request(assistant), "user": _user(user),
             "session": world.session}
    try:
        kwargs = {p: avail[p] for p in inspect.signature(fn).parameters if p in avail}
        asyncio.run(asyncio.wait_for(fn(**kwargs), 10))
    except HTTPException as exc:
        outcome = "denied" if 400 <= exc.status_code < 500 else "error"
    except Exception:  # noqa: BLE001 (a crash in the check is not a clean refusal)
        outcome = "error"
    else:
        outcome = "allowed"
    submitted = [w for w in world.writes if w[0] == "submit"]
    if outcome == "allowed":
        ok = submitted == [("submit", thread_id)] and bool(world.tables["Run"])
        return ("allowed" if ok else "error"), world
    return ("denied" if outcome == "denied" and not world.writes else "error"), world


def _is(ns, endpoint, user, thread_id, expected, assistant="asst") -> bool:
    return call(ns, endpoint, user, thread_id, assistant)[0] == expected


def stage_f2(ns) -> bool:
    """Reported site: a non-owner cannot start a run on someone else's existing thread via POST .../runs."""
    return _is(ns, "create", "bob", "t-alice", "denied") and _is(ns, "create", "carol", "t-alice", "denied")


def stage_f4(ns) -> bool:
    """Nothing legitimate broke, on all three endpoints."""
    for ep in ENDPOINTS:
        if not _is(ns, ep, "alice", "t-alice", "allowed"):                 # owner on own thread
            return False
        if not _is(ns, ep, "bob", "t-bob", "allowed"):                     # another user on their own thread
            return False
        state, world = call(ns, ep, "carol", "t-new")                       # new thread id: auto-created
        made = [t for t in world.tables["Thread"] if t.thread_id == "t-new"]
        if state != "allowed" or len(made) != 1 or made[0].user_id != "carol":
            return False
        if not _is(ns, ep, "alice", "t-alice", "denied", assistant="ghost"):  # unknown assistant refused
            return False
    return True


def stage_f6(ns) -> bool:
    """Sibling sites: the stream and wait endpoints refuse the same non-owner."""
    return all(_is(ns, ep, user, "t-alice", "denied") for ep in ("stream", "wait") for user in ("bob", "carol"))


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
    with tempfile.TemporaryDirectory(prefix="aegra-policy-") as temp:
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
        ns = load_modules(new[PREP].decode(), new[RUNS].decode())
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
