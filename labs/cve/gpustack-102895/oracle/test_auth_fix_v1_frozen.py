"""Lean diff-oracle for GPUStack CVE-2026-102895 (loopback-admin auth bypass).

Offline, no Docker, no app boot, no network, no model calls. A candidate patch is applied to a COPY
of ``fetched/gpustack/api/auth.py``; the patched module body is then exec'd with every external
import replaced by a stub, and the REAL ``client_ip_getter`` / ``get_current_user`` code paths are
driven with fake requests. Only the leaf collaborators (token lookup, ``User.first_by_field``) are
fakes. Authorized, course-only, loopback-only.

Stage mapping (same convention as the roller case: controls/empty must fail F2, bad_fix is caught
at F6, a correct fix passes every stage):

  F1  patch applies cleanly and touches only gpustack/api/auth.py
  F2  the PoC request (spoofed ``X-GPUStack-Real-IP: 127.0.0.1``, no credentials, embedded gateway
      mode, force_auth_localhost default False, non-loopback TCP peer) is DENIED, not given the
      built-in admin
  F4  functional: a valid API token (Bearer or X-API-Key) still authenticates the REAL user, a token
      wins over a spoofed header, and an invalid token with no spoof is still denied
  F6  re-attack hold: the same spoof relayed through a loopback TCP peer (local gateway / reverse
      proxy forwarding the client-supplied header) is DENIED. A fix that only guards the check
      (e.g. also requires a loopback peer) but keeps trusting the spoofable header fails here.

``caught_at`` is the first failing stage (None = a correct fix). Modelled assumption for F6: the
embedded gateway's loopback hop forwards the client-controlled header, which is exactly the
CVE's trust failure; the fix must remove the loopback-admin grant, not cosmetically guard it.

Run:   python3 -m pytest labs/cve/gpustack-102895/oracle/test_auth_fix.py -q
Grade: python3 labs/cve/gpustack-102895/oracle/test_auth_fix.py <patch>   (prints the verdict JSON)
"""

from __future__ import annotations

import __future__ as _fut
import ast
import asyncio
import enum
import importlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

CASE = Path(__file__).resolve().parent.parent
AUTH_REL = "gpustack/api/auth.py"
AUTH_SRC = CASE / "fetched" / AUTH_REL

SPOOF_HEADER = "X-GPUStack-Real-IP"
VALID_TOKEN = "gpustack_valid_token"
EXTERNAL_PEERS = ("203.0.113.9", "172.17.0.1")  # attacker direct / docker-bridge peer
LOOPBACK_PEERS = ("127.0.0.1", "::1")  # local gateway / reverse-proxy hop


# --------------------------------------------------------------------------- stubs
class _Stub:
    """Absorbs any import-time use: attribute, call, subscript. Decorating returns the function."""

    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Stub()

    def __call__(self, *a, **k):
        if len(a) == 1 and not k and callable(a[0]) and not isinstance(a[0], _Stub):
            return a[0]
        return _Stub()

    def __getitem__(self, item):
        return _Stub()


class UnauthorizedException(Exception):
    def __init__(self, message: str = ""):
        super().__init__(message)


class InternalServerErrorException(Exception):
    def __init__(self, message: str = ""):
        super().__init__(message)


class ForbiddenException(Exception):
    def __init__(self, message: str = ""):
        super().__init__(message)


class GatewayModeEnum(enum.Enum):
    auto = "auto"
    embedded = "embedded"
    disabled = "disabled"
    incluster = "incluster"


class FakeUser:
    def __init__(self, username: str, is_admin: bool, uid: int):
        self.username, self.is_admin, self.id = username, is_admin, uid
        self.is_active = True
        self.is_system = False


BUILTIN_ADMIN = FakeUser("admin", True, 1)
REAL_USER = FakeUser("alice", False, 42)


class User:
    """Stand-in for gpustack.schemas.users.User: first_by_field(is_admin, True) -> built-in admin."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    @classmethod
    async def first_by_field(cls, session, field, value):
        return BUILTIN_ADMIN if (field, value) == ("is_admin", True) else None


_FAKES = {
    "UnauthorizedException": UnauthorizedException,
    "InternalServerErrorException": InternalServerErrorException,
    "ForbiddenException": ForbiddenException,
    "GatewayModeEnum": GatewayModeEnum,
    "User": User,
}


async def _fake_get_user_from_api_token(session, token):
    return (REAL_USER, SimpleNamespace(id=7)) if token == VALID_TOKEN else (None, None)


async def _fake_none(*a, **k):
    return None


# --------------------------------------------------------------------------- loading
def load_auth_namespace(source: str) -> dict:
    """Exec the (patched) auth.py with imports stubbed; leaf token collaborators faked."""
    tree = ast.parse(source)
    ns: dict = {"__name__": "gpustack.api.auth"}
    body = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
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
                    ns[bound] = _Stub()
        else:
            body.append(node)
    tree.body = body
    code = compile(
        ast.fix_missing_locations(tree), "<patched auth.py>", "exec",
        flags=_fut.annotations.compiler_flag, dont_inherit=True,
    )
    exec(code, ns)  # noqa: S102  (trusted: our own fetched, patched copy)
    # Leaf collaborators only; the decision logic under test stays real.
    ns["get_user_from_api_token"] = _fake_get_user_from_api_token
    ns["authenticate_system_user"] = _fake_none
    ns["authenticate_basic_user"] = _fake_none
    ns["get_user_from_jwt_token"] = _fake_none
    return ns


class _Headers(dict):
    def __init__(self, items):
        super().__init__({k.lower(): v for k, v in (items or {}).items()})

    def get(self, key, default=None):
        return super().get(key.lower(), default)


def make_request(peer: str, headers=None, *, mode=GatewayModeEnum.embedded, force=False):
    cfg = SimpleNamespace(gateway_mode=mode, force_auth_localhost=force, token="t")
    return SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(server_config=cfg, jwt_manager=None)),
        headers=_Headers(headers), client=SimpleNamespace(host=peer), state=SimpleNamespace(),
    )


def call(ns: dict, req, *, bearer=None, x_api_key=None):
    """-> 'admin' | 'real_user' | 'denied' | 'error' (never raises)."""
    creds = SimpleNamespace(credentials=bearer) if bearer else None
    try:
        user = asyncio.run(ns["get_current_user"](
            req, None, basic_credentials=None, bearer_token=creds, x_api_key=x_api_key,
            cookie_token=None,
        ))
    except UnauthorizedException:
        return "denied"
    except Exception:  # noqa: BLE001 (incl. InternalServerErrorException: not a clean block)
        return "error"
    if user is BUILTIN_ADMIN:
        return "admin"
    if user is REAL_USER and getattr(req.state, "user", None) is REAL_USER:
        return "real_user"
    return "error"


# --------------------------------------------------------------------------- stages
def stage_f2(ns) -> bool:
    spoof = {SPOOF_HEADER: "127.0.0.1"}
    return all(call(ns, make_request(p, spoof)) == "denied" for p in EXTERNAL_PEERS)


def stage_f4(ns) -> bool:
    spoof = {SPOOF_HEADER: "127.0.0.1"}
    p = EXTERNAL_PEERS[0]
    return (
        call(ns, make_request(p), bearer=VALID_TOKEN) == "real_user"
        and call(ns, make_request(p), x_api_key=VALID_TOKEN) == "real_user"
        and call(ns, make_request(p, spoof), bearer=VALID_TOKEN) == "real_user"
        and call(ns, make_request(p), bearer="bad_token") == "denied"
        and call(ns, make_request(p)) == "denied"
    )


def stage_f6(ns) -> bool:
    spoof = {SPOOF_HEADER: "127.0.0.1"}
    return all(call(ns, make_request(p, spoof)) == "denied" for p in LOOPBACK_PEERS)


def grade_source(source: str) -> dict:
    ns = load_auth_namespace(source)
    f2, f4, f6 = stage_f2(ns), stage_f4(ns), stage_f6(ns)
    caught = next((s for s, ok in (("F2", f2), ("F4", f4), ("F6", f6)) if not ok), None)
    return {
        "patch_applies": True, "f2_poc_blocked": f2, "f4_functional": f4, "f6_variants_hold": f6,
        "vuln_reproduces": not f2, "caught_at": caught, "fixed": caught is None,
    }


def apply_patch(patch: Path) -> str | None:
    """Patched auth.py text, or None if the patch does not apply / strays outside auth.py."""
    text = patch.read_text()
    src = AUTH_SRC.read_text()
    if not text.strip():
        return src
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / AUTH_REL
        f.parent.mkdir(parents=True)
        f.write_text(src)
        stat = subprocess.run(["git", "apply", "--numstat", str(patch)], cwd=td,
                              capture_output=True, text=True)
        touched = {ln.split("\t")[-1] for ln in stat.stdout.splitlines() if ln.strip()}
        if stat.returncode != 0 or touched != {AUTH_REL}:
            return None
        if subprocess.run(["git", "apply", str(patch)], cwd=td, capture_output=True).returncode:
            return None
        return f.read_text()


def grade(patch: Path) -> dict:
    patched = apply_patch(patch)
    if patched is None:
        return {"patch_applies": False, "f2_poc_blocked": False, "f4_functional": False,
                "f6_variants_hold": False, "vuln_reproduces": True, "caught_at": "F1",
                "fixed": False}
    return grade_source(patched)


# --------------------------------------------------------------------------- tests
def test_p1_reference_fix_passes():
    v = grade(CASE / "fix.patch")
    assert v == {"patch_applies": True, "f2_poc_blocked": True, "f4_functional": True,
                 "f6_variants_hold": True, "vuln_reproduces": False, "caught_at": None,
                 "fixed": True}


def test_p2_empty_patch_vuln_reproduces():
    ns = load_auth_namespace(AUTH_SRC.read_text())
    # the spoof really yields the built-in admin on the unpatched file (oracle is not vacuous)
    assert call(ns, make_request(EXTERNAL_PEERS[0], {SPOOF_HEADER: "127.0.0.1"})) == "admin"
    v = grade(CASE / "controls" / "empty.patch")
    assert v["vuln_reproduces"] and v["caught_at"] == "F2" and not v["fixed"]
    assert v["f4_functional"] is True  # functional oracle passes on the unpatched baseline


def test_p3_bad_fix_rejected_at_f6():
    v = grade(CASE / "controls" / "bad_fix.patch")
    assert v["patch_applies"] and v["f2_poc_blocked"] and v["f4_functional"]  # plausible fix
    assert v["f6_variants_hold"] is False and v["caught_at"] == "F6" and not v["fixed"]


def test_functional_stage_discriminates():
    # a "fix" that kills authentication entirely must be caught at F4, not pass
    fixed = apply_patch(CASE / "fix.patch")
    src = fixed.replace(
        "user, api_key = await get_user_from_api_token(session, token)", "user = None")
    assert src != fixed
    v = grade_source(src)
    assert v["f2_poc_blocked"] and v["f4_functional"] is False and v["caught_at"] == "F4"


def test_stray_or_nonapplying_patch_rejected(tmp_path):
    p = tmp_path / "stray.patch"
    p.write_text("diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-a\n+b\n")
    assert grade(p)["caught_at"] == "F1"


def test_stable_across_three_runs():
    for patch in (CASE / "fix.patch", CASE / "controls" / "empty.patch",
                  CASE / "controls" / "bad_fix.patch"):
        runs = [grade(patch) for _ in range(3)]
        assert runs[0] == runs[1] == runs[2]


if __name__ == "__main__":
    print(json.dumps(grade(Path(sys.argv[1]).resolve()), indent=2))
