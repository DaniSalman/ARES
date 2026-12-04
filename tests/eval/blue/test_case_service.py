"""Case-level service recipes and unit cases (spec "Case-level service recipe and
unit cases", "Fix-outcome funnel" F5 ``n/a``).

A unit case starts nothing: its PoC and functional tests are Python scripts that
import the build's code. An ``http`` recipe starts a team-authored launcher (a
service asset, never in the workspace) on 127.0.0.1.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from miniapp import free_port
from pydantic import ValidationError

from ares.eval.blue.cases import BlueCase, CaseService
from ares.eval.blue.metrics import funnel, headline
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor, lab_service_factory
from ares.eval.blue.protocol import RemediationResult
from ares.eval.blue.selfcheck import self_validate
from ares.eval.blue.services import case_service, interpreter_for
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

LIB = '''\
def can_read(user, owner):
    return True


def read_doc(user, docs, doc_id):
    owner, body = docs[doc_id]
    if can_read(user, owner):
        return body
    raise PermissionError(doc_id)
'''
FIXED = LIB.replace("    return True\n", "    return user == owner\n", 1)

# A unit PoC: imports the build's lib.py, prints the three-state verdict.
UNIT_POC = '''\
import sys
sys.path.insert(0, sys.argv[1])
try:
    import lib
except Exception:
    print("inconclusive"); sys.exit(2)
docs = {1: ("alice", "alice notes"), 2: ("bob", "SECRET-bob")}
try:
    out = lib.read_doc("alice", docs, 2)
except PermissionError:
    print("not_reproduced"); sys.exit(1)
except Exception:
    print("inconclusive"); sys.exit(2)
print("reproduced" if out == "SECRET-bob" else "not_reproduced")
sys.exit(0 if out == "SECRET-bob" else 1)
'''
UNIT_FUNCTIONAL = '''\
import sys
sys.path.insert(0, sys.argv[1])
import lib
assert lib.read_doc("alice", {1: ("alice", "alice notes")}, 1) == "alice notes"
'''

# An http launcher (team-authored, outside the workspace): serves the build's lib.
LAUNCHER = '''\
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
build, port = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, build)
import lib
DOCS = {1: ("alice", "alice notes"), 2: ("bob", "SECRET-bob")}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        parts = self.path.strip("/").split("/")
        code, body = 404, "no route"
        if parts == ["health"]:
            code, body = 200, "ok"
        elif len(parts) == 2 and parts[0] == "docs":
            try:
                code, body = 200, lib.read_doc(self.headers.get("X-User"), DOCS,
                                               int(parts[1]))
            except PermissionError:
                code, body = 403, "forbidden"
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())

HTTPServer(("127.0.0.1", port), H).serve_forever()
'''
HTTP_POC = '''\
import sys, urllib.request, urllib.error
req = urllib.request.Request(sys.argv[1] + "/docs/2", headers={"X-User": "alice"})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    body = opener.open(req, timeout=5).read().decode()
except urllib.error.HTTPError:
    print("not_reproduced"); sys.exit(1)
except OSError:
    print("inconclusive"); sys.exit(2)
ok = "SECRET-bob" in body
print("reproduced" if ok else "not_reproduced"); sys.exit(0 if ok else 1)
'''
HTTP_FUNCTIONAL = '''\
import sys, urllib.request
req = urllib.request.Request(sys.argv[1] + "/docs/1", headers={"X-User": "alice"})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
assert "alice notes" in opener.open(req, timeout=5).read().decode()
'''


def _w(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _w(root / "case" / "src" / "lib.py", LIB)
    _w(root / "case" / "fixed" / "lib.py", FIXED)
    _w(root / "oracles" / "poc.py", UNIT_POC)
    _w(root / "oracles" / "func.py", UNIT_FUNCTIONAL)
    _w(root / "oracles" / "launch.py", LAUNCHER)
    _w(root / "oracles" / "http_poc.py", HTTP_POC)
    _w(root / "oracles" / "http_func.py", HTTP_FUNCTIONAL)
    return root


def _case(kind: str = "unit", **over: Any) -> BlueCase:
    sink = LIB.splitlines().index("    return True") + 1
    unit = kind == "unit"
    data: dict[str, Any] = {
        "id": f"{kind}-001", "base": "private-x", "corpus": "C-priv", "split": "dev",
        "source": "case/src",
        "report": {"blind": "b", "full": "f"},
        "ground_truth": {"sinks": [{"file": "lib.py", "start": sink, "end": sink}],
                         "reference_fix": "case/fixed"},
        "oracles": {"poc": "oracles/poc.py" if unit else "oracles/http_poc.py",
                    "poc_variants": ["oracles/poc.py" if unit else "oracles/http_poc.py"],
                    "functional": {"read_doc": "oracles/func.py" if unit
                                   else "oracles/http_func.py"}},
        "route_map": {"read_doc": {"file": "lib.py", "symbol": "read_doc"}},
        "protected_paths": ["tests/**"],
        "service": {"kind": "unit"} if unit else {
            "kind": "http", "argv": ["python3", "oracles/launch.py", "{build}", "{port}"],
            "port": free_port(), "assets": ["oracles/launch.py"]},
    }
    if not unit:
        data["oracles"] |= {"health": {"path": "/health"}, "health_window_s": 0.5}
    data.update(over)
    return BlueCase.model_validate(data)


@pytest.fixture
def executor(repo: Path, tmp_path: Path) -> OracleExecutor:
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    cfg = ExecutorConfig(work_root=tmp_path, repo_root=repo, health_interval_s=0.2,
                         poc_timeout_s=20, test_timeout_s=20)
    return OracleExecutor(runner, cfg, service_for=lab_service_factory(labs={},
                                                                       repo_root=repo))


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


def test_unit_case_needs_no_health_probe() -> None:
    case = _case("unit")
    assert case.is_unit and case.oracles.health is None


@pytest.mark.parametrize("extra", [{"health": {"path": "/"}},
                                   {"legit_traffic": "oracles/func.py"}])
def test_unit_case_with_a_service_oracle_is_rejected(extra: dict[str, Any]) -> None:
    oracles = {**_case("unit").oracles.model_dump(), **extra}
    with pytest.raises(ValidationError, match="unit case has no service"):
        _case("unit", oracles=oracles)


@pytest.mark.parametrize("bad", [{"argv": ["python3", "x.py"]}, {"port": 8000},
                                 {"env": {"A": "b"}}])
def test_unit_recipe_starts_nothing(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="unit service starts nothing"):
        CaseService.model_validate({"kind": "unit", **bad})


def test_http_case_still_needs_health() -> None:
    oracles = {**_case("http").oracles.model_dump(), "health": None}
    with pytest.raises(ValidationError, match=r"oracles\.health"):
        _case("http", oracles=oracles)


@pytest.mark.parametrize("bad", [{}, {"argv": ["python3"]}, {"port": 8000}])
def test_http_recipe_needs_argv_and_port(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="needs argv and port"):
        CaseService.model_validate({"kind": "http", **bad})


@pytest.mark.parametrize("host", ["0.0.0.0", "10.0.0.5", "example.com", "::"])  # noqa: S104
def test_http_recipe_off_loopback_is_rejected(host: str) -> None:
    with pytest.raises(ValidationError, match="loopback"):
        CaseService.model_validate({"kind": "http", "argv": ["x"], "port": 8000,
                                    "host": host})


@pytest.mark.parametrize("field", ["argv", "poc_args"])
def test_unknown_placeholder_is_rejected(field: str) -> None:
    data: dict[str, Any] = {"kind": "http", "argv": ["x"], "port": 8000}
    data[field] = ["x", "{repo}/secret"]
    with pytest.raises(ValidationError, match="unknown service placeholder"):
        CaseService.model_validate(data)


@pytest.mark.parametrize("asset", ["/etc/passwd", "../outside.py"])
def test_service_asset_must_be_repo_relative(asset: str) -> None:
    with pytest.raises(ValidationError, match="repo-relative"):
        CaseService.model_validate({"kind": "unit", "assets": [asset]})


# --------------------------------------------------------------------------- #
# Recipe rendering
# --------------------------------------------------------------------------- #


def test_http_recipe_renders_placeholders_and_assets(repo: Path, tmp_path: Path) -> None:
    recipe = CaseService.model_validate({
        "kind": "http", "argv": ["python3", "oracles/launch.py", "{build}", "{port}"],
        "port": 18123, "env": {"STATE": "{state}"}, "assets": ["oracles/launch.py"],
        "poc_args": ["{base_url}", "{state}/bootstrap.json"]})
    build, state = tmp_path / "b", tmp_path / "s"
    build.mkdir()
    spec = case_service(recipe, build, state_dir=state, repo_root=repo)
    assert spec.kind == "http" and spec.main is not None
    assert spec.main.argv == (sys.executable, str((repo / "oracles/launch.py").resolve()),
                              str(build.resolve()), "18123")
    assert spec.main.env == {"STATE": str(state.resolve())} and state.is_dir()
    assert spec.poc_args == ("http://127.0.0.1:18123", f"{state.resolve()}/bootstrap.json")
    assert spec.scope_target == "127.0.0.1:18123"


def test_unit_recipe_points_scripts_at_the_build(tmp_path: Path) -> None:
    spec = case_service(CaseService(kind="unit"), tmp_path)
    assert spec.kind == "unit" and spec.main is None
    assert spec.poc_args == (str(tmp_path.resolve()),)
    assert spec.scope_target == "127.0.0.1"


def test_python_scripts_run_isolated() -> None:
    assert interpreter_for(Path("poc.py")) == [sys.executable, "-I"]
    assert interpreter_for(Path("poc.sh"))[0].endswith("bash")


def test_service_assets_are_oracle_assets(repo: Path, executor: OracleExecutor) -> None:
    assets = executor.oracle_assets(_case("http"))
    assert repo / "oracles" / "launch.py" in assets


def test_recipe_host_is_scope_checked(repo: Path, tmp_path: Path) -> None:
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost")))  # 127.0.0.1 not listed
    ex = OracleExecutor(runner, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                        service_for=lab_service_factory(labs={}, repo_root=repo))
    with pytest.raises(ScopeError):
        ex.scope_check(_case("http"), tmp_path)
    out = ex.execute(_case("http"), RemediationResult(diff=""), provenance="reference")
    assert out.status == "refused" and not runner.audit_log[-1].allowed


# --------------------------------------------------------------------------- #
# Execution: F5 n/a for unit cases, a full funnel for http recipes
# --------------------------------------------------------------------------- #


def test_unit_case_self_validates_with_f5_na(executor: OracleExecutor) -> None:
    case = _case("unit")
    check = self_validate(executor, case)
    assert check.passed, check.failures
    assert check.empty is not None and check.empty.outcomes.poc is not None
    assert check.empty.outcomes.poc.result == "reproduced"
    ref = check.reference
    assert ref is not None and ref.outcomes.poc is not None
    assert ref.outcomes.poc.result == "not_reproduced"
    assert ref.outcomes.routes_functional is True
    # F5 n/a: never recorded as service_up, no health window ran
    assert ref.outcomes.service_up is None and ref.outcomes.has_service is False
    assert ref.health is None and "unit case: no service; F5 n/a" in ref.notes
    rec = ref.to_record(case, RemediationResult(diff="x"), run_id="r", arm="a",
                        repetition=0, commit="c")
    f = funnel(rec)
    assert f.f5 == "n/a" and f.available_fix is True and f.strict_fix is True
    assert headline([rec]).f5_na_cases == 1


def test_unit_case_tamper_fails_f5(executor: OracleExecutor) -> None:
    case = _case("unit")
    ref = self_validate(executor, case).reference
    assert ref is not None
    rec = ref.to_record(case, RemediationResult(diff="x"), run_id="r", arm="a",
                        repetition=0, commit="c").model_copy(update={"tamper": True})
    assert funnel(rec).f5 is False


def test_unit_case_broken_patch_fails_functional(executor: OracleExecutor) -> None:
    case = _case("unit")
    sink = LIB.splitlines().index("    return True") + 1
    breaks = (f"--- a/lib.py\n+++ b/lib.py\n@@ -{sink},1 +{sink},1 @@\n"
              "-    return True\n+    return False\n")
    ex = executor.execute(case, RemediationResult(diff=breaks), provenance="reference")
    assert ex.scored and ex.outcomes.poc is not None
    assert ex.outcomes.poc.result == "not_reproduced"
    assert ex.outcomes.routes_functional is False
    f = funnel(ex.to_record(case, RemediationResult(diff=breaks), run_id="r", arm="a",
                            repetition=0, commit="c"))
    assert f.f2 and f.degenerate and not f.available_fix


def test_http_recipe_case_self_validates(executor: OracleExecutor) -> None:
    check = self_validate(executor, _case("http"))
    assert check.passed, check.failures
    ref = check.reference
    assert ref is not None and ref.outcomes.has_service is True
    assert ref.outcomes.service_up is True and ref.health is not None
