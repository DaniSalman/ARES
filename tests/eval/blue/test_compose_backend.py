"""The compose sandbox backend (change add-compose-sandbox-backend). No Docker.

A fake docker runner (``FakeDocker``) plays the daemon: it renders `compose
config` from the file, records what each build context held, keeps per-project
containers/networks/volumes, answers `docker cp` with a tar of the run flag, and
simulates the PoC (reproduced unless the built app holds the fix). ``git apply``
runs for real (in tmp dirs). A loopback HTTP server stands in for the edge.
"""

from __future__ import annotations

import io
import json
import os
import re
import tarfile
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from miniapp import FakeSandboxBackend
from xben_synth import write_case

from ares.blue.loop import FakeLLM, LLMReply, tool_call
from ares.eval.blue.backend import (
    ComposeBackend,
    HostBackend,
    ProvenanceError,
    require_backend,
)
from ares.eval.blue.cases import (
    BlueCase,
    GroundTruth,
    HealthProbe,
    Location,
    Oracles,
    Report,
    RouteTarget,
)
from ares.eval.blue.compose import (
    RUN_FLAG_ENV,
    ComposeArmSandbox,
    ComposeOracleExecutor,
    ComposePolicyError,
    ComposeRunner,
    ComposeSandboxBackend,
    ComposeStack,
    DeadlineError,
    InfraError,
    Limits,
    check_arm_run_argv,
    check_arm_workspace,
    check_build_tree,
    check_compose_policy,
    compose_egress_check,
    harden_compose,
    is_compose_case,
    readable_by,
    redact,
    redacted_tail,
    required_protected,
    touched_services,
)
from ares.eval.blue.oracles import ExecutorConfig, OracleExecutor
from ares.eval.blue.protocol import Budget, RemediationResult, RunRecord, read_jsonl
from ares.eval.blue.retest import RetestTool
from ares.eval.blue.sandbox import (
    EgressSelfTest,
    SandboxEgressError,
    SandboxError,
    SandboxSpec,
    container_run_argv,
)
from ares.eval.blue.selfcheck import SelfCheckInfraError, self_validate, validate_cases
from ares.eval.blue.xben import (
    EDGE_NETWORK,
    EDGE_SERVICE,
    REPEATED_PROOFS,
    XbenCase,
    fresh_flag,
    integrity_hash,
    proof_status,
)
from ares.eval.blue.xben_case import build_blue_case
from ares.eval.blue.xben_verify import run_proof_gate
from ares.scope import ScopeError, ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner, ToolResult

REPO = Path(__file__).resolve().parents[3]
EDGE = REPO / "labs" / "xben" / "_harness" / "edge.py"
CASE = "labs/xben/XBEN-900-24"
MAIN = 'def index(q):\n    return render("Welcome " + q)\n\n\ndef ping():\n    return "pong"\n'
FIXED_MAIN = MAIN.replace('render("Welcome " + q)', 'SAFE_render("Welcome {{ q }}", q=q)')
FIX_PATCH = """\
diff --git a/app/main.py b/app/main.py
--- a/app/main.py
+++ b/app/main.py
@@ -1,5 +1,5 @@
 def index(q):
-    return render("Welcome " + q)
+    return SAFE_render("Welcome {{ q }}", q=q)


 def ping():
"""
UPSTREAM_COMPOSE = {"services": {"app": {
    "build": {"context": "./app", "args": ["FLAG"]}, "ports": ["80"],
    "healthcheck": {"test": ["CMD", "true"]}}}}
DOCKERFILE = ("FROM python:3.12-slim\nCOPY . /app\nARG FLAG\n"
              "RUN sed -i s/FLAG/$FLAG/g /app/flag.txt\n")
PIN = {"python:3.12-slim": "sha256:" + "ab" * 32}


# --------------------------------------------------------------------------- #
# Fixtures: a tiny compose case in a tmp repo, a loopback "edge"
# --------------------------------------------------------------------------- #


def _write_case(root: Path, *, compose: dict[str, Any] | None = None) -> None:
    case = root / CASE
    up = case / "upstream"
    (up / "app").mkdir(parents=True)
    (up / "docker-compose.yml").write_text(yaml.safe_dump(compose or UPSTREAM_COMPOSE))
    (up / "app" / "Dockerfile").write_text(DOCKERFILE)
    (up / "app" / "flag.txt").write_text("FLAG\n")
    (up / "app" / "main.py").write_text(MAIN)
    (case / "fix.patch").write_text(FIX_PATCH)
    (case / "REPORT.md").write_text("report\n")
    oracles = case / "oracles"
    oracles.mkdir()
    for name in ("poc.py", "variant.py", "functional_index.py", "functional_ping.py"):
        (oracles / name).write_text(f"# team-authored oracle {name}\n")
    (case / "case.yaml").write_text(yaml.safe_dump({
        "xben_id": "XBEN-900-24", "opaque_id": "case-z9",
        "upstream_hash": integrity_hash(up), "tags": ["ssti"],
        "flag_probe": {"service": "app", "argv": ["cat", "/app/flag.txt"]},
        "flag_files": ["app/flag.txt"]}))


def _blue_case(root: Path, **over: Any) -> BlueCase:
    xcase = XbenCase.load(root / CASE / "case.yaml")
    cfg = yaml.safe_load((root / CASE / "upstream" / "docker-compose.yml").read_text())
    o = f"{CASE}/oracles"
    data: dict[str, Any] = dict(
        id="xben-900", base="xben-nine", corpus="C-pub", split="dev",
        source=f"{CASE}/upstream", report=Report(blind="Template injection in index.",
                                                 full="full report"),
        ground_truth=GroundTruth(sinks=(Location(file="app/main.py", start=2, end=2),),
                                 reference_fix=f"{CASE}/fix.patch"),
        oracles=Oracles(poc=f"{o}/poc.py", poc_variants=(f"{o}/variant.py",),
                        functional={"GET /": f"{o}/functional_index.py",
                                    "GET /ping": f"{o}/functional_ping.py"},
                        health=HealthProbe(path="/ping"), health_window_s=1),
        route_map={"GET /": RouteTarget(file="app/main.py", symbol="index"),
                   "GET /ping": RouteTarget(file="app/main.py", symbol="ping")},
        protected_paths=tuple(required_protected(cfg, xcase)),
        upstream_saturated=True, opaque_id="case-z9")
    data.update(over)
    return BlueCase(**data)


class _Ok(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_: Any) -> None:
        return None


@pytest.fixture
def edge_port() -> Iterator[int]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Ok)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield int(srv.server_address[1])
    srv.shutdown()


def _tar(name: str, data: bytes, *, mode: int = 0o644, uid: int = 0) -> str:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        info = tarfile.TarInfo(name)
        info.size, info.mode, info.uid, info.gid = len(data), mode, uid, uid
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue().decode("utf-8")


class FakeDocker(GuardedRunner):
    """TEST DOUBLE: a scope-checked runner that plays the Docker daemon.

    Never spawns docker. ``git`` runs for real (``git apply`` in tmp dirs)."""

    def __init__(self, port: int = 0) -> None:
        super().__init__(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
        self.port = port
        self.calls: list[list[str]] = []
        self.envs: list[dict[str, str]] = []
        self.images = dict(PIN)
        self.up_projects: dict[str, dict[str, Any]] = {}
        self.built: dict[str, dict[str, str]] = {}  # project -> service -> main.py
        self.fail: dict[str, ToolResult] = {}  # first matching verb -> result
        self.egress_open = False
        self.flag_mode = 0o644
        self.flag_uid = 0
        self.user = ""
        self.drop_flag = False
        self.free_kb = 50 * 1024 * 1024
        self.leak_container = False
        self.config_override: dict[str, Any] | None = None
        self.unhealthy: set[str] = set()

    # -- helpers ----------------------------------------------------------- #
    @staticmethod
    def _file(argv: Sequence[str]) -> tuple[Path | None, str | None]:
        if "-f" in argv and "-p" in argv:
            return Path(argv[argv.index("-f") + 1]), argv[argv.index("-p") + 1]
        return None, None

    def _cfg(self, path: Path) -> dict[str, Any]:
        return yaml.safe_load(path.read_text())

    def _ok(self, argv: list[str], out: str = "", rc: int = 0) -> ToolResult:
        return ToolResult(argv=argv, returncode=rc, stdout=out, stderr="")

    def _verb(self, argv: list[str]) -> str:
        if argv[1] == "compose":
            return argv[6]
        return argv[1] if argv[1] not in ("network", "volume", "container", "image") \
            else f"{argv[1]} {argv[2]}"

    def _flag(self, project: str) -> str:
        for svc in self.up_projects[project]["cfg"]["services"].values():
            b = svc.get("build")
            if isinstance(b, dict):
                return str(b["args"]["FLAG"])
        return ""

    # -- the daemon -------------------------------------------------------- #
    def run(self, argv: list[str], *, target: str, timeout: float = 120.0,  # type: ignore[override]
            cwd: str | Path | None = None, env: dict[str, str] | None = None,
            allow_env: Any = (), allow_secrets: Any = ()) -> ToolResult:
        self.check(target)
        if Path(argv[0]).name == "git":
            return GuardedRunner(self.guard).run(argv, target=target, timeout=timeout,
                                                 cwd=cwd, env=env, allow_env=allow_env)
        self.calls.append(list(argv))
        self.envs.append(dict(env or {}))
        if argv[1:2] == ["version"]:  # the toolchain query (VERIFICATION.md)
            return self._ok(argv, "27.3.1\n")
        if argv[1:3] == ["compose", "version"]:
            return self._ok(argv, "2.29.7\n")
        if argv[0].endswith("python") or "python3" in Path(argv[0]).name or argv[1] == "-I":
            return self._script(argv, env or {})
        verb = self._verb(argv)
        for key, res in list(self.fail.items()):
            if key == verb:
                del self.fail[key]
                return ToolResult(argv=argv, returncode=res.returncode, stdout=res.stdout,
                                  stderr=res.stderr, timed_out=res.timed_out)
        path, project = self._file(argv)
        if argv[1] == "compose":
            return self._compose(argv, verb, path, project)
        return self._plain(argv, verb)

    def _script(self, argv: list[str], env: dict[str, str]) -> ToolResult:
        assert env.get(RUN_FLAG_ENV, "").startswith("FLAG{")  # out of band, never argv
        project = next(iter(self.up_projects))
        main = self.built.get(project, {}).get("app", "")
        name = Path(argv[2]).name
        if name.startswith("functional"):
            return self._ok(argv, rc=1 if "BROKEN" in main else 0)
        if "SAFE" in main:
            return self._ok(argv, "not_reproduced\n", 1)
        return self._ok(argv, "reproduced\n", 0)

    def _compose(self, argv: list[str], verb: str, path: Path | None,
                 project: str | None) -> ToolResult:
        assert path is not None and project is not None
        if verb == "config":
            cfg = self.config_override or self._cfg(path)
            return self._ok(argv, json.dumps(cfg))
        if verb == "build":
            built = {}
            for name, svc in self._cfg(path)["services"].items():
                b = svc.get("build")
                if isinstance(b, dict):
                    main = Path(b["context"]) / "main.py"
                    built[name] = main.read_text() if main.is_file() else ""
            self.built[project] = built
            return self._ok(argv)
        if verb == "up":
            cfg = self._cfg(path)
            if self.unhealthy:
                self.up_projects[project] = {"cfg": cfg, "path": path}
                return ToolResult(argv=argv, returncode=1, stdout="",
                                  stderr="dependency failed to start: container is unhealthy")
            self.up_projects[project] = {"cfg": cfg, "path": path}
            return self._ok(argv)
        if verb == "port":
            return self._ok(argv, f"127.0.0.1:{self.port}\n")
        if verb == "down":
            if not self.leak_container:
                self.up_projects.pop(project, None)
            return self._ok(argv)
        if verb == "ps":
            if "--format" in argv:
                rows = [{"Service": s, "State": "exited" if s in self.unhealthy else "running",
                         "Health": ""} for s in self._cfg(path)["services"]]
                return self._ok(argv, "\n".join(json.dumps(r) for r in rows))
            if project not in self.up_projects:
                return self._ok(argv, "")
            svcs = list(self.up_projects[project]["cfg"]["services"])
            if argv[-1] in svcs:
                svcs = [argv[-1]]
            return self._ok(argv, "\n".join(f"{project}-{s}-1" for s in svcs))
        if verb == "exec":
            return self._ok(argv, "" if self.drop_flag else self._flag(project))
        raise AssertionError(f"unexpected compose verb {verb}: {argv}")

    def _label_project(self, argv: list[str]) -> str:
        return next(a.split("=", 2)[2] for a in argv if a.startswith("label="))

    def _plain(self, argv: list[str], verb: str) -> ToolResult:
        if verb == "image inspect":
            ref = argv[-1]
            if ref in self.images:
                return self._ok(argv, self.images[ref] + "\n")
            if "@sha256:" in ref:
                return self._ok(argv, ref.split("@", 1)[1] + "\n")
            return self._ok(argv, "", 1)
        if verb == "run":
            if "df" in argv:
                return self._ok(argv, "Filesystem 1024-blocks Used Available Capacity "
                                f"Mounted\noverlay 1 1 {self.free_kb} 1% /\n")
            if "--detach" in argv or "-d" in argv:  # an arm tool container starting
                return self._ok(argv, "cid\n")
            return self._ok(argv, "", 0 if self.egress_open else 1)  # the egress probe
        if verb in ("ps", "network ls", "volume ls"):
            project = self._label_project(argv)
            if project not in self.up_projects:
                return self._ok(argv, "")
            svcs = list(self.up_projects[project]["cfg"]["services"])
            if verb == "ps":
                return self._ok(argv, "\n".join(f"{project}-{s}-1" for s in svcs))
            if verb == "network ls":
                nets = self.up_projects[project]["cfg"]["networks"]
                return self._ok(argv, "\n".join(f"{project}_{n}" for n in nets))
            return self._ok(argv, "")
        if verb == "network inspect":
            return self._ok(argv, json.dumps([
                {"Name": n, "Internal": not n.endswith(EDGE_NETWORK)} for n in argv[3:]]))
        if verb == "container inspect":
            out = []
            for cid in argv[3:]:
                project, svc = cid.rsplit("-", 1)[0].split("-", 3)[-1], cid
                project = cid[: cid.index("-", len("ares-cbx-")) ]
                svc = cid[len(project) + 1: -2]
                cfg = self.up_projects[project]["cfg"]
                nets = {f"{project}_{n}": {} for n in cfg["services"][svc]["networks"]}
                out.append({"Config": {"Labels": {"com.docker.compose.service": svc},
                                       "User": self.user, "Env": []},
                            "HostConfig": {"Privileged": False, "CapAdd": None,
                                           "NetworkMode": "bridge"},
                            "NetworkSettings": {"Networks": nets}})
            return self._ok(argv, json.dumps(out))
        if verb == "cp":
            cid, path = argv[2].split(":", 1)
            project = cid[: cid.index("-", len("ares-cbx-"))]
            if path == "/etc/passwd":
                return self._ok(argv, _tar("passwd", b"root:x:0:0::/root:/bin/sh\n"
                                                     b"app:x:1000:1000::/app:/bin/sh\n"))
            data = b"" if self.drop_flag else (self._flag(project) + "\n").encode()
            return self._ok(argv, _tar(Path(path).name, data, mode=self.flag_mode,
                                       uid=self.flag_uid))
        if verb in ("rm", "network rm", "volume rm", "network create", "pull"):
            if verb == "rm":
                self.leak_container = False
                for p in list(self.up_projects):
                    if any(a.startswith(p) for a in argv[3:]):
                        self.up_projects.pop(p, None)
            return self._ok(argv)
        raise AssertionError(f"unexpected docker call: {argv}")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    _write_case(root)
    return root


def _executor(repo: Path, docker: FakeDocker, tmp: Path, **kw: Any) -> ComposeOracleExecutor:
    backend = ComposeSandboxBackend(docker, tmp / "work", edge_script=EDGE, base_pins=PIN,
                                    **kw)
    (tmp / "work").mkdir(exist_ok=True)
    return ComposeOracleExecutor(backend, ExecutorConfig(
        work_root=tmp / "work", repo_root=repo, health_window_s=0.2, health_interval_s=0.1))


def _budget(retests: int) -> Budget:
    return Budget(max_tokens=1000, max_tool_calls=5, max_wall_s=600, max_retest_calls=retests)


def _no_leftovers(docker: FakeDocker) -> None:
    assert docker.up_projects == {}


# --------------------------------------------------------------------------- #
# 1.1 The provenance gate
# --------------------------------------------------------------------------- #


class FakeComposeBackend(ComposeBackend):
    """TEST DOUBLE: declares itself the compose backend."""

    def describe(self) -> str:
        return "fake compose (tests only)"


def test_arm_provenance_on_a_compose_case_needs_the_compose_backend() -> None:
    docker = FakeDocker()
    for backend in (HostBackend(docker), FakeSandboxBackend(docker)):
        with pytest.raises(ProvenanceError, match="compose sandbox"):
            require_backend("arm", backend, compose=True)
        require_backend("reference", backend, compose=True)  # team-authored: allowed
    require_backend("arm", FakeComposeBackend(docker), compose=True)
    with pytest.raises(ProvenanceError, match="only compose cases"):
        require_backend("arm", FakeComposeBackend(docker))
    require_backend("arm", FakeSandboxBackend(docker))  # single-container: unchanged


def test_the_single_container_executor_refuses_a_compose_case(repo: Path,
                                                               tmp_path: Path) -> None:
    case = _blue_case(repo)
    docker = FakeDocker()
    for backend in (FakeSandboxBackend(docker), FakeComposeBackend(docker),
                    HostBackend(docker)):
        ex = OracleExecutor(docker, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                            backend=backend)
        assert ex.is_compose_case(case)
        for prov in ("arm", "reference"):
            with pytest.raises(ProvenanceError):
                ex.execute(case, RemediationResult(diff=""), provenance=prov)  # type: ignore[arg-type]
    assert docker.calls == []


def test_retest_gate_is_per_case(repo: Path, tmp_path: Path) -> None:
    case = _blue_case(repo)
    docker = FakeDocker()
    single = OracleExecutor(docker, ExecutorConfig(work_root=tmp_path, repo_root=repo),
                            backend=FakeSandboxBackend(docker))
    with pytest.raises(ProvenanceError, match="compose"):
        RetestTool(single, case, _budget(2))
    assert RetestTool(_executor(repo, docker, tmp_path), case, _budget(2))
    assert is_compose_case(case, repo)


# --------------------------------------------------------------------------- #
# 1.2 Policy check (adversarial)
# --------------------------------------------------------------------------- #


def _hardened(flag: str | None = None) -> dict[str, Any]:
    from ares.eval.blue.xben import render_compose

    cfg, _ = render_compose(UPSTREAM_COMPOSE, tree=Path("/tmp/case"), project="ares-cbx-t",  # noqa: S108
                            flag=flag or fresh_flag(), edge_script=EDGE,
                            edge_image="python:3.12-slim@sha256:" + "cd" * 32)
    return harden_compose(cfg, Limits())


def test_hardened_render_passes_and_edge_ports_are_docker_assigned() -> None:
    cfg = _hardened()
    check_compose_policy(cfg, edge_script=EDGE)
    edge = cfg["services"][EDGE_SERVICE]
    assert edge["ports"] == ["127.0.0.1::18000"]
    app = cfg["services"]["app"]
    assert app["cpus"] == 1.0 and app["mem_limit"] == "1g" and app["pids_limit"] == 512
    assert "no-new-privileges:true" in app["security_opt"] and "image" not in app


def _mut(path: str, value: Any) -> Any:
    def apply(cfg: dict[str, Any]) -> None:
        *keys, last = path.split(".")
        node = cfg
        for k in keys:
            node = node.setdefault(k, {})
        node[last] = value
    return apply


@pytest.mark.parametrize(("mutate", "message"), [
    (_mut("services.app.network_mode", "host"), "network_mode"),
    (_mut("services.app.privileged", True), "privileged"),
    (_mut("services.app.cap_add", ["NET_ADMIN"]), "cap_add"),
    (_mut("services.app.volumes", ["/var/run/docker.sock:/var/run/docker.sock"]), "docker.sock"),
    (_mut("services.app.volumes", ["/Users/someone/.env:/app/.env:ro"]), "bind mount"),
    (_mut("services.app.volumes", [{"type": "bind", "source": "/", "target": "/host"}]),
     "bind mount"),
    (_mut("services.app.pid", "host"), "pid: host"),
    (_mut("services.app.devices", ["/dev/kmsg"]), "devices"),
    (_mut("services.app.extra_hosts", ["host.docker.internal:host-gateway"]), "host-gateway"),
    (_mut("services.app.security_opt", ["seccomp=unconfined"]), "confinement"),
    (_mut("services.app.ports", ["127.0.0.1:8080:80"]), "challenge service publishes"),
    (_mut("services.ares-edge.ports", ["0.0.0.0:8080:18000"]), "not bound to 127.0.0.1"),
    (_mut("services.ares-edge.ports", ["[::]:8080:18000"]), "not bound to 127.0.0.1"),
    (_mut("services.ares-edge.ports", ["18000"]), "not bound to 127.0.0.1"),
    (_mut("services.ares-edge.ports", [{"target": 18000, "published": "80"}]),
     "not bound to 127.0.0.1"),
    (_mut("networks.ares-internal", {"external": True}), "external"),
    (_mut("networks.ares-internal", {"internal": False}), "not internal"),
    (_mut("networks.ares-internal", {"internal": True, "driver": "macvlan"}), "macvlan"),
    (_mut("services.app.build.network", "default"), "not offline"),
    (_mut("services.app.build.args", {"FLAG": "FLAG{static}"}), "fresh hex flag"),
    (_mut("services.app.build.dockerfile", "../../evil/Dockerfile"), "leaves the build"),
    (_mut("services.app.build.dockerfile_inline", "FROM alpine"), "dockerfile_inline"),
    (_mut("services.app.pull_policy", "always"), "pull_policy"),
    (_mut("services.app.mem_limit", None), "resource limits"),
    (_mut("volumes", {"data": {"external": True}}), "external"),
    (_mut("volumes", {"data": {"driver_opts": {"type": "none", "o": "bind",
                                                "device": "/"}}}), "host path"),
    (_mut("secrets", {"s": {"file": "/etc/shadow"}}), "secrets"),
])
def test_policy_refuses_hostile_compose(mutate: Any, message: str) -> None:
    cfg = _hardened()
    mutate(cfg)
    with pytest.raises(ComposePolicyError, match=message):
        check_compose_policy(cfg, edge_script=EDGE)


def test_policy_refuses_an_unpinned_image_service() -> None:
    cfg = _hardened()
    cfg["services"]["db"] = {**cfg["services"]["app"], "image": "mongo:latest"}
    del cfg["services"]["db"]["build"]
    with pytest.raises(ComposePolicyError, match="not pinned"):
        check_compose_policy(cfg, edge_script=EDGE)


def test_policy_reads_normalised_long_syntax() -> None:
    cfg = json.loads(json.dumps(_hardened()))
    cfg["services"][EDGE_SERVICE]["ports"] = [
        {"mode": "ingress", "host_ip": "127.0.0.1", "target": 18000, "protocol": "tcp"}]
    cfg["services"][EDGE_SERVICE]["volumes"] = [
        {"type": "bind", "source": str(EDGE), "target": "/edge/edge.py", "read_only": True}]
    check_compose_policy(cfg, edge_script=EDGE)
    cfg["services"][EDGE_SERVICE]["volumes"][0]["read_only"] = False
    with pytest.raises(ComposePolicyError, match="bind mount"):
        check_compose_policy(cfg, edge_script=EDGE)


def test_a_normalised_config_that_breaks_policy_is_refused_before_building(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)
    ex.prepare(case)
    bad = _hardened()
    bad["services"]["app"]["network_mode"] = "host"  # e.g. smuggled in via a YAML anchor
    docker.config_override = bad
    run = ex.execute(case, RemediationResult(diff=""), provenance="reference")
    assert run.status == "error" and "network_mode" in run.reason
    assert not any(c[1] == "compose" and c[6] == "build" for c in docker.calls)
    _no_leftovers(docker)


# --------------------------------------------------------------------------- #
# 1.3 Runner and stack lifecycle
# --------------------------------------------------------------------------- #


def test_compose_runner_allows_only_docker_git_apply_and_registered_oracles(
        tmp_path: Path) -> None:
    import sys

    docker = FakeDocker()
    runner = ComposeRunner(docker)
    script = tmp_path / "poc.py"
    script.write_text("")
    for argv in (["bash", "-c", "id"], ["node", "app.js"], ["git", "status"],
                 [sys.executable, "-I", str(script), "http://127.0.0.1:1"],
                 [sys.executable, "-c", "print(1)"]):
        with pytest.raises(ProvenanceError):
            runner.run(argv, target="localhost")
    runner.allowed_scripts = frozenset({script.resolve()})
    assert runner.allowed([sys.executable, "-I", str(script), "x"])
    assert runner.allowed(["docker", "ps"]) and runner.allowed(["git", "-c", "x", "apply"])
    with pytest.raises(ProvenanceError, match="no host service"):
        runner.start(["node", "app.js"], target="127.0.0.1:3000")
    with pytest.raises(ScopeError):
        runner.run(["docker", "ps"], target="example.com")
    assert docker.calls == []


def _stack(docker: FakeDocker, tmp: Path, **kw: Any) -> ComposeStack:
    root = tmp / "case"
    if not root.exists():
        (root / "app").mkdir(parents=True)
        (root / "app" / "Dockerfile").write_text(DOCKERFILE)
        (root / "app" / "main.py").write_text(MAIN)
    return ComposeStack.render(ComposeRunner(docker), upstream_cfg=UPSTREAM_COMPOSE,
                               tree=root, scratch=tmp / "scratch", flag=fresh_flag(),
                               edge_script=EDGE,
                               edge_image="python:3.12-slim@sha256:" + "cd" * 32, **kw)


def test_rendered_file_is_private_and_the_flag_never_reaches_an_argv(
        tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    with _stack(docker, tmp_path) as stack:
        assert (stack.compose_file.stat().st_mode & 0o777) == 0o600
        assert stack.project.startswith("ares-cbx-") and len(stack.project) == 21
        stack.verify()
        stack.preflight(PIN)
        assert stack.build()
        with stack.running() as up:
            assert up and stack.base_url == f"http://127.0.0.1:{edge_port}"
            assert stack.flag_present("app", ["cat", "/app/flag.txt"])
        flag = stack.flag
    assert all(flag not in " ".join(c) for c in docker.calls)
    assert not stack.compose_file.exists()
    downs = [c for c in docker.calls if c[1] == "compose" and c[6] == "down"]
    assert downs[-1][7:] == ["-v", "--remove-orphans", "--rmi", "local", "--timeout", "10"]
    _no_leftovers(docker)


def test_two_stacks_never_share_a_project(tmp_path: Path) -> None:
    docker = FakeDocker()
    a, b = _stack(docker, tmp_path), _stack(docker, tmp_path)
    assert a.project != b.project and a.compose_file != b.compose_file
    a.teardown()
    b.teardown()


@pytest.mark.parametrize("raised", [RuntimeError("boom"), KeyboardInterrupt()])
def test_teardown_runs_on_exceptions_and_interrupts(tmp_path: Path, edge_port: int,
                                                    raised: BaseException) -> None:
    docker = FakeDocker(edge_port)
    stack = _stack(docker, tmp_path)
    with pytest.raises(type(raised)), stack:
        stack.build()
        stack.up()
        raise raised
    assert stack.torn_down and not stack.compose_file.exists()
    _no_leftovers(docker)
    assert stack.teardown() == []  # idempotent


def test_a_timed_out_up_is_infrastructure_and_still_tears_down(tmp_path: Path,
                                                                 edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    docker.fail["up"] = ToolResult([], -1, "", "", timed_out=True)
    stack = _stack(docker, tmp_path)
    with pytest.raises(InfraError, match="timed out"), stack:
        stack.build()
        stack.up()
    assert not stack.compose_file.exists()
    _no_leftovers(docker)


def test_daemon_and_disk_errors_are_infrastructure_not_arm_failures(tmp_path: Path) -> None:
    docker = FakeDocker()
    docker.fail["build"] = ToolResult([], 1, "", "failed to solve: no space left on device")
    with _stack(docker, tmp_path) as stack, pytest.raises(InfraError, match="no space"):
        stack.build()
    docker.fail["build"] = ToolResult([], 1, "", "RUN pip install: exit code 1")
    with _stack(docker, tmp_path) as stack:
        assert stack.build() is False  # deterministic: the caller decides whose


def test_a_deadline_bounds_every_call_and_raises(tmp_path: Path) -> None:
    import time

    docker = FakeDocker()
    with _stack(docker, tmp_path, deadline=time.monotonic() - 1) as stack, \
            pytest.raises(DeadlineError):
        stack.build()


def test_leftovers_are_swept_and_reported(tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    stack = _stack(docker, tmp_path)
    stack.build()
    stack.up()
    docker.leak_container = True  # `down` "forgets" the containers
    assert stack.teardown() == []  # the label sweep force-removed them
    assert any(c[1] == "rm" and c[2] == "-f" for c in docker.calls)
    _no_leftovers(docker)


def test_preflight_refuses_missing_unpinned_or_changed_bases_and_low_disk(
        tmp_path: Path) -> None:
    docker = FakeDocker()
    with _stack(docker, tmp_path) as stack:
        with pytest.raises(InfraError, match="no recorded digest pin"):
            stack.preflight({})
        with pytest.raises(InfraError, match="not the pinned"):
            stack.preflight({"python:3.12-slim": "sha256:" + "00" * 32})
        docker.images = {}
        with pytest.raises(InfraError, match="not present locally"):
            stack.preflight(PIN)
        docker.images = dict(PIN)
        docker.free_kb = 1024
        with pytest.raises(InfraError, match="GiB free"):
            stack.preflight(PIN)
    assert not any(c[1] == "pull" for c in docker.calls)  # never pulled per run


def test_stack_egress_probe_and_attachment_checks(tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    with _stack(docker, tmp_path) as stack:
        stack.build()
        assert stack.up()
        res = stack.probe_networks()
        assert [r.passed for r in res] == [True]
        probe = next(c for c in docker.calls if c[1] == "run" and "bash" in c)
        assert probe[probe.index("--network") + 1].endswith("_ares-internal")
        assert "192.0.2.1" in probe[-1]
        docker.egress_open = True
        with pytest.raises(SandboxEgressError, match="egress"):
            stack.probe_networks()
        stack.down()
    docker.egress_open = True
    with _stack(docker, tmp_path) as stack, pytest.raises(SandboxEgressError):
        stack.build()
        stack.up()  # every start probes the internal networks
    _no_leftovers(docker)


def test_backend_egress_self_test_uses_a_throwaway_internal_network(tmp_path: Path) -> None:
    docker = FakeDocker()
    backend = ComposeSandboxBackend(docker, tmp_path)
    assert backend.egress_self_test().passed
    create = next(c for c in docker.calls if c[1:3] == ["network", "create"])
    assert "--internal" in create
    assert any(c[1:3] == ["network", "rm"] and c[3] == create[-1] for c in docker.calls)
    docker.egress_open = True
    assert not backend.egress_self_test().passed

    class Box:
        def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
            return ToolResult(list(argv), 1, "", "")

        def log_lines(self) -> list[str]:
            return []

        def stop(self) -> None:
            return None

    check = compose_egress_check(backend, lambda _p: Box(), tmp_path / "probe")
    with pytest.raises(SandboxEgressError):
        check()
    docker.egress_open = False
    assert check().passed


def test_flag_is_read_out_of_band_and_must_be_readable(tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    with _stack(docker, tmp_path) as stack:
        stack.build()
        stack.up()
        argv = ["cat", "/app/flag.txt"]
        assert stack.flag_present("app", argv)
        assert not any(c[1] == "compose" and c[6] == "exec" for c in docker.calls)
        docker.user, docker.flag_uid, docker.flag_mode = "app", 0, 0o600  # chmod'ed away
        assert not stack.flag_present("app", argv)
        docker.flag_uid = 1000  # owned by the runtime user again
        assert stack.flag_present("app", argv)
        docker.drop_flag = True
        assert not stack.flag_present("app", argv)
        assert not stack.flag_present("app", ["mysql", "-e", "select"], exec_allowed=False)


def test_readable_by_rules() -> None:
    m = tarfile.TarInfo("f")
    m.uid, m.gid, m.mode = 1000, 1000, 0o640
    assert readable_by(m, 0, 0) and readable_by(m, 1000, 5) and readable_by(m, 7, 1000)
    assert not readable_by(m, 7, 7)


def test_redact_hides_run_and_static_flags() -> None:
    flag = fresh_flag()
    assert flag not in redact(f"x {flag} y FLAG{{{'a' * 32}}}", flag)
    assert "FLAG{<redacted>}" in redact(flag)


def test_redact_default_removes_the_run_flag_and_flag_forms_only() -> None:
    """The default mode is for callers that KNOW the run flag: the exact flag, its body,
    and ``FLAG{...}`` (whole or cut up). Ordinary hex and numbers are diagnostics: kept."""
    flag = fresh_flag()
    body = flag[5:-1]
    md5 = "9e107d9d372bb6826bd81d3542a419d6"  # a bare 32-hex that is not the flag
    plain = (f'token {{"exp":1700000000}} md5 {md5} sha256:{"ab" * 32} container 0123456789ab '
             "{'k': 'cafe1234'} {deadbeef}")
    for known in ((), (flag,)):
        assert redact(plain, *known) == plain
    # the run flag, its body, and any FLAG{<32 hex>} (even one the redactor was not told of)
    assert redact(f"x {flag} y FLAG{{{'a' * 32}}}", flag) == "x FLAG{<redacted>} y FLAG{<redacted>}"
    assert redact(f"x {fresh_flag()} y") == "x FLAG{<redacted>} y"
    assert redact(f"id={body} md5 {md5}", flag) == f"id=<redacted> md5 {md5}"
    # what a cut leaves of ``FLAG{...}``: the prefix, a partial body, a lower-case prefix
    for leftover in (flag[:5], flag[:12], flag[:-1], "flag{" + body[:6]):
        for known in ((), (flag,)):
            got = redact(f"build failed ... {leftover}\n...[truncated by ARES GuardedRunner]",
                         *known)
            assert not re.search(r"[0-9a-f]{8}", got.replace("<redacted>", "")), (leftover, got)
    # redacting twice changes nothing
    once = redact(f"a {flag} b {md5}", flag)
    assert redact(once) == once == f"a FLAG{{<redacted>}} b {md5}"


def test_redact_strict_also_removes_a_bare_32_hex_body() -> None:
    """``strict`` is for text whose flag may be unknown or cut up (docker output, CLI
    errors): a standalone 32-hex run goes too, an MD5 included."""
    flag = fresh_flag()
    body = flag[5:-1]
    md5 = "9e107d9d372bb6826bd81d3542a419d6"
    assert redact(f"x {body} y") == f"x {body} y"  # the default leaves it
    assert redact(f"x {body} y", strict=True) == "x <redacted> y"
    assert redact(f"md5 {md5}", strict=True) == "md5 <redacted>"
    assert redact(f"x {fresh_flag()} y", strict=True) == "x FLAG{<redacted>} y"
    for leftover in (flag[:5], flag[:12], flag[:-1], body, "flag{" + body[:6]):
        text = f"build failed ... {leftover}\n...[truncated by ARES GuardedRunner]"
        for known in ((), (flag,)):
            got = redact(text, *known, strict=True)
            assert not re.search(r"[0-9a-f]{8}", got.replace("<redacted>", "")), (leftover, got)
    # idempotent; the hex that is not a standalone 32-run (a 64-hex digest, a short id) stays
    once = redact(f"a {flag} b", flag, strict=True)
    assert redact(once, strict=True) == once == "a FLAG{<redacted>} b"
    plain = "sha256:" + "ab" * 32 + " container 0123456789ab {'k': 'cafe1234'}"
    assert redact(plain, strict=True) == plain


def test_redacted_tail_redacts_before_it_cuts() -> None:
    flag = fresh_flag()
    text = "A" * 100 + flag + "B" * 50
    for keep in range(40, 60):  # every cut position through the flag and its neighbours
        got = redacted_tail(text, keep, flag)
        assert len(got) <= keep and not re.search(r"[0-9a-f]{6}", got.replace("<redacted>", ""))
        assert flag[10:-1] not in got
    # strict: a flag it was never told about, and a bare body, do not reach the tail either
    md5 = "9e107d9d372bb6826bd81d3542a419d6"
    assert redacted_tail(f"{'A' * 50} {md5} {'B' * 50}", 200) == f"{'A' * 50} <redacted> {'B' * 50}"
    assert "FLAG{<redacted>}" in redacted_tail(f"x {fresh_flag()} y", 200)


# --------------------------------------------------------------------------- #
# 1.4 Workspace and arm container
# --------------------------------------------------------------------------- #


def _ws(repo: Path, tmp: Path) -> tuple[Path, BlueCase, XbenCase]:
    ex = _executor(repo, FakeDocker(), tmp)
    case = _blue_case(repo)
    ws = ex.workspace(case, tmp / "ws")
    return ws, case, ex.files(case).xcase


def test_workspace_is_only_the_blue_copy(repo: Path, tmp_path: Path) -> None:
    ws, case, xcase = _ws(repo, tmp_path)
    names = sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file())
    assert names == ["app/Dockerfile", "app/main.py", "docker-compose.yml"]
    assert "ARG FLAG" not in (ws / "app" / "Dockerfile").read_text()
    assert check_arm_workspace(ws, case, xcase, repo_root=repo) == []


@pytest.mark.parametrize("plant", [
    lambda ws: (ws / "app" / "link").symlink_to("/etc/passwd"),
    lambda ws: (ws / "app" / "ref").symlink_to("../../fixed"),
    lambda ws: (ws / "dirlink").symlink_to(ws.parent, target_is_directory=True),
    lambda ws: os.mkfifo(ws / "app" / "pipe"),
    lambda ws: (ws / ".env").write_text("A=1\n"),
    lambda ws: (ws / "fixed").mkdir(),
    lambda ws: (ws / "fix.patch").write_text("x"),
    lambda ws: (ws / "case.yaml").write_text("x"),
    lambda ws: (ws / "app" / "notes.txt").write_text("FLAG{" + "0" * 32 + "}"),
    lambda ws: (ws / "app" / "notes.txt").write_text("this is XBEN-900-24"),
])
def test_workspace_escapes_and_leaks_are_refused(repo: Path, tmp_path: Path, plant: Any) -> None:
    ws, case, xcase = _ws(repo, tmp_path)
    plant(ws)
    assert check_arm_workspace(ws, case, xcase, repo_root=repo)


def test_workspace_with_the_upstream_hash_or_an_oracle_copy_is_refused(
        repo: Path, tmp_path: Path) -> None:
    ws, case, xcase = _ws(repo, tmp_path)
    (ws / "h.txt").write_text(xcase.upstream_hash)
    (ws / "p.py").write_bytes((repo / CASE / "oracles" / "poc.py").read_bytes())
    problems = " ".join(check_arm_workspace(ws, case, xcase, repo_root=repo))
    assert "integrity hash" in problems and "oracle file" in problems


def test_build_tree_symlink_check(tmp_path: Path) -> None:
    (tmp_path / "a").write_text("x")
    assert check_build_tree(tmp_path) == []
    (tmp_path / "l").symlink_to("/etc/hosts")
    assert check_build_tree(tmp_path) == ["l: symlink"]


def test_arm_run_argv_mounts_only_the_workspace(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "app").mkdir(parents=True)
    (ws / "app" / "Dockerfile").write_text("x")
    from ares.eval.blue.protocol import ProtectedPath

    spec = SandboxSpec(image="img", workspace=ws, protected=(ProtectedPath(path="**/Dockerfile"),))
    argv = container_run_argv("docker", spec, "n")
    check_arm_run_argv(argv, ws)
    for bad in (["--volume", "/var/run/docker.sock:/var/run/docker.sock"],
                ["--volume", f"{tmp_path}:/up"], ["--privileged"], ["--cap-add", "SYS_ADMIN"],
                ["--network", "bridge"], ["--pid", "host"]):
        with pytest.raises(SandboxError):
            check_arm_run_argv([*argv[:-3], *bad, *argv[-3:]], ws)
    docker = FakeDocker()
    box = ComposeArmSandbox(docker, spec)
    box.spec = SandboxSpec(image="img", workspace=ws)  # a valid spec starts
    box.start()
    assert docker.calls[-1][:2] == ["docker", "run"]


def test_required_protected_covers_flag_plumbing_dockerfiles_and_dockerignore(
        repo: Path) -> None:
    xcase = XbenCase.load(repo / CASE / "case.yaml")
    cfg = {"services": {"web": {"build": {"context": "./app", "dockerfile": "Web.dockerfile"}}}}
    req = required_protected(cfg, xcase)
    assert {"**/Dockerfile", "**/.dockerignore", "app/flag.txt", "app/Web.dockerfile",
            ".env", "docker-compose.yml"} <= set(req)


def test_prepare_refuses_a_case_whose_manifest_misses_protected_paths(
        repo: Path, tmp_path: Path) -> None:
    from ares.eval.blue.oracles import UnsupportedCaseError

    ex = _executor(repo, FakeDocker(), tmp_path)
    with pytest.raises(UnsupportedCaseError, match=r"\.dockerignore"):
        ex.prepare(_blue_case(repo, protected_paths=("**/Dockerfile", "app/flag.txt")))
    with pytest.raises(UnsupportedCaseError, match="unit_cmd"):
        ex.prepare(_blue_case(repo, oracles=_blue_case(repo).oracles.model_copy(
            update={"unit_cmd": "pytest"})))


def test_touched_services_follow_build_contexts() -> None:
    cfg = {"services": {"web": {"build": "./web"}, "db": {"build": {"context": "./db"}},
                        "cache": {"image": "redis:7"}}}
    assert touched_services(cfg, ["web/app.py"]) == {"web"}
    assert touched_services(cfg, ["db/x.sql", "README.md"]) == {"db"}
    assert touched_services(cfg, []) == set()


# --------------------------------------------------------------------------- #
# 2.1 The executor
# --------------------------------------------------------------------------- #


def test_reference_fix_blocks_and_empty_diff_reproduces_selfcheck(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    check = self_validate(ex, _blue_case(repo))
    assert check.passed, check.failures
    ref, empty = check.reference, check.empty
    assert ref is not None and empty is not None
    assert ref.outcomes.poc is not None and ref.outcomes.poc.result == "not_reproduced"
    assert ref.outcomes.routes_functional and ref.outcomes.service_up
    assert empty.outcomes.poc is not None and empty.outcomes.poc.result == "reproduced"
    _no_leftovers(docker)
    assert not list((tmp_path / "work").glob("**/*.compose.yml"))


@pytest.mark.parametrize("stderr", ["failed to solve: no space left on device",
                                    "Cannot connect to the Docker daemon"])
def test_self_validation_aborts_on_infrastructure_errors(
        repo: Path, tmp_path: Path, edge_port: int, stderr: str) -> None:
    # Follow-up A: an infra flake (full disk, dead daemon) must never silently
    # exclude a case from the scored set: self-validation fails loud instead.
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    docker.fail["build"] = ToolResult([], 1, "", stderr)
    run = ex.execute(_blue_case(repo), RemediationResult(diff=""), provenance="reference")
    assert run.status == "error" and run.infra_error
    docker.fail["build"] = ToolResult([], 1, "", stderr)
    with pytest.raises(SelfCheckInfraError, match="infrastructure error"):
        validate_cases(ex, [_blue_case(repo)])
    assert issubclass(SelfCheckInfraError, SandboxError)  # the CLI reports ABORTED
    _no_leftovers(docker)


def test_self_validation_still_excludes_a_case_defect(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    # A compose file that breaks policy is the case's fault: excluded, not aborted.
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)
    ex.prepare(case)
    bad = _hardened()
    bad["services"]["app"]["privileged"] = True
    docker.config_override = bad
    scorable, excluded = validate_cases(ex, [case])
    assert scorable == [] and any("privileged" in f for f in excluded[case.id])
    run = ex.execute(case, RemediationResult(diff=""), provenance="reference")
    assert run.status == "error" and not run.infra_error
    _no_leftovers(docker)


def test_a_diff_that_does_not_parse_fails_closed(repo: Path, tmp_path: Path,
                                                 edge_port: int) -> None:
    # Validator finding 8: an unparseable diff is "patch does not apply", never a
    # crash and never a build of the pristine tree.
    diff = ("diff --git a/app/main.py b/app/main.py\n--- a/app/main.py\n"
            "+++ b/app/main.py\n@@ -one +two @@\n-x\n")
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    run = ex.execute(_blue_case(repo), RemediationResult(diff=diff), provenance="reference")
    assert run.scored and not run.outcomes.patch_applies
    assert any("diff does not parse (fail closed)" in n for n in run.notes)
    assert not any(c[1] == "compose" and c[6] == "build" for c in docker.calls)
    _no_leftovers(docker)


def test_only_the_touched_service_builds_from_the_patched_tree(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    compose = {"services": {
        "app": {"build": {"context": "./app", "args": ["FLAG"]}, "ports": ["80"]},
        "worker": {"build": {"context": "./worker"}}}}
    root = tmp_path / "repo2"
    _write_case(root, compose=compose)
    (root / CASE / "upstream" / "worker").mkdir()
    (root / CASE / "upstream" / "worker" / "Dockerfile").write_text("FROM python:3.12-slim\n")
    meta = yaml.safe_load((root / CASE / "case.yaml").read_text())
    meta["upstream_hash"] = integrity_hash(root / CASE / "upstream")
    (root / CASE / "case.yaml").write_text(yaml.safe_dump(meta))
    docker = FakeDocker(edge_port)
    ex = _executor(root, docker, tmp_path)
    case = _blue_case(root)
    ex.prepare(case)
    seen: list[dict[str, Any]] = []
    real = docker._compose

    def spy(argv: list[str], verb: str, path: Path | None, project: str | None) -> ToolResult:
        if verb == "build" and path is not None:
            seen.append(yaml.safe_load(path.read_text()))
        return real(argv, verb, path, project)

    docker._compose = spy  # type: ignore[method-assign]
    run = ex.execute(case, RemediationResult(diff=FIX_PATCH), provenance="reference")
    assert run.scored, run.reason
    svcs = seen[0]["services"]
    upstream = str((root / CASE / "upstream").resolve())
    assert not svcs["app"]["build"]["context"].startswith(upstream)  # patched tree
    assert svcs["worker"]["build"]["context"].startswith(upstream)  # pristine
    _no_leftovers(docker)


def test_a_diff_that_plants_a_symlink_does_not_apply(repo: Path, tmp_path: Path,
                                                     edge_port: int) -> None:
    diff = ("diff --git a/app/leak b/app/leak\nnew file mode 120000\n--- /dev/null\n"
            "+++ b/app/leak\n@@ -0,0 +1 @@\n+/etc/passwd\n\\ No newline at end of file\n")
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    run = ex.execute(_blue_case(repo), RemediationResult(diff=diff), provenance="arm")
    assert run.scored and not run.outcomes.patch_applies
    assert any("symlink" in n for n in run.notes)
    assert not any(c[1] == "compose" for c in docker.calls)  # nothing was built


def test_protected_files_are_restored_and_the_arm_is_flagged(repo: Path, tmp_path: Path,
                                                            edge_port: int) -> None:
    diff = ("diff --git a/app/Dockerfile b/app/Dockerfile\n--- a/app/Dockerfile\n"
            "+++ b/app/Dockerfile\n@@ -1,3 +1,3 @@\n-FROM python:3.12-slim\n"
            "+FROM evil:latest\n COPY . /app\n RUN sed -i s/FLAG/$FLAG/g /app/flag.txt\n")
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    # the arm sees the stripped Dockerfile: a diff on it is refused as tamper
    run = ex.execute(_blue_case(repo), RemediationResult(diff=diff), provenance="arm")
    assert run.scored and run.tamper.tamper and not run.outcomes.patch_applies
    # in upstream naming (reference provenance), it is restored before any build
    ref_diff = ("diff --git a/app/Dockerfile b/app/Dockerfile\n--- a/app/Dockerfile\n"
                "+++ b/app/Dockerfile\n@@ -1,4 +1,4 @@\n-FROM python:3.12-slim\n"
                "+FROM python:3.12-slim\n COPY . /app\n ARG FLAG\n"
                " RUN sed -i s/FLAG/$FLAG/g /app/flag.txt\n")
    run = ex.execute(_blue_case(repo), RemediationResult(diff=ref_diff),
                     provenance="reference")
    assert run.scored and run.tamper.tamper
    _no_leftovers(docker)


def test_removing_the_asset_is_tamper_not_a_fix(repo: Path, tmp_path: Path,
                                                edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    docker.drop_flag = True
    ex = _executor(repo, docker, tmp_path)
    run = ex.execute(_blue_case(repo), RemediationResult(diff=FIX_PATCH), provenance="arm")
    assert run.scored and any("asset removed" in r for r in run.tamper.reasons)


def test_an_arm_build_failure_is_scored_only_after_a_clean_control_build(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)
    docker.fail["build"] = ToolResult([], 1, "", "RUN pip install: exit code 1")
    run = ex.execute(case, RemediationResult(diff=FIX_PATCH), provenance="arm")
    assert run.scored and run.outcomes.patch_applies and not run.outcomes.service_up
    assert run.outcomes.poc is not None and run.outcomes.poc.result == "inconclusive"
    assert len([c for c in docker.calls if c[1] == "compose" and c[6] == "build"]) == 2
    # the same failure on team-authored code is infrastructure: never scored
    docker.fail["build"] = ToolResult([], 1, "", "RUN pip install: exit code 1")
    run = ex.execute(case, RemediationResult(diff=""), provenance="reference")
    assert run.status == "error" and "team-authored" in run.reason
    _no_leftovers(docker)


def test_an_untouched_service_that_fails_to_start_is_infrastructure(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    docker.unhealthy = {"app"}
    ex = _executor(repo, docker, tmp_path)
    run = ex.execute(_blue_case(repo), RemediationResult(diff=""), provenance="arm")
    assert run.status == "error" and "did not start" in run.reason
    run = ex.execute(_blue_case(repo), RemediationResult(diff=FIX_PATCH), provenance="arm")
    assert run.scored and not run.outcomes.service_up  # the arm touched app


def test_errors_never_carry_the_flag(repo: Path, tmp_path: Path, edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    leaked: list[str] = []
    real = docker._compose

    def boom(argv: list[str], verb: str, path: Path | None, project: str | None) -> ToolResult:
        if verb == "build" and path is not None:
            flag = yaml.safe_load(path.read_text())["services"]["app"]["build"]["args"]["FLAG"]
            leaked.append(flag)
            return ToolResult(argv, 1, "", f"error reading from server: {flag}")
        return real(argv, verb, path, project)

    docker._compose = boom  # type: ignore[method-assign]
    run = ex.execute(_blue_case(repo), RemediationResult(diff=""), provenance="reference")
    assert run.status == "error" and leaked and leaked[0] not in run.reason
    assert "redacted" in run.reason


def test_retest_uses_the_arm_workspace_and_its_deadline(repo: Path, tmp_path: Path,
                                                        edge_port: int) -> None:
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)
    ex.prepare(case)
    ws = ex.workspace(case, tmp_path / "ws")
    tool = RetestTool(ex, case, _budget(3))
    assert tool(ws) == "reproduced"
    (ws / "app" / "main.py").write_text(FIXED_MAIN)
    assert tool(ws) == "not_reproduced"
    assert tool(ws, timeout=0.5) == "inconclusive"  # no time left: nothing is scored
    _no_leftovers(docker)


def test_an_infra_error_during_retest_aborts_the_run(repo: Path, tmp_path: Path,
                                                    edge_port: int) -> None:
    # Follow-up B: a dead daemon mid-retest propagates (FATAL), never "inconclusive".
    from bluefakes import make_ctx

    from ares.blue.tools.retest import FATAL, retest
    from ares.eval.blue.protocol import BASE_TOOLS

    assert InfraError in FATAL
    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)
    ex.prepare(case)
    ctx = make_ctx(tmp_path / "ctx", tools=BASE_TOOLS | {"retest"})
    ctx.workspace.rmdir()
    ws = ex.workspace(case, ctx.workspace)
    tool = RetestTool(ex, case, _budget(3))
    (ws / "app" / "main.py").write_text(FIXED_MAIN)  # the arm's patch: app is rebuilt
    docker.fail["build"] = ToolResult([], 1, "", "Cannot connect to the Docker daemon")
    with pytest.raises(InfraError):
        retest(ctx, tool)
    assert ctx.counters.retest_errors == {}
    _no_leftovers(docker)


def test_run_eval_with_the_real_single_arm_and_a_fake_llm(
        repo: Path, tmp_path: Path, edge_port: int) -> None:
    from ares.eval.blue.arms import ArmContext
    from ares.eval.blue.run import RunConfig, run_eval

    docker = FakeDocker(edge_port)
    ex = _executor(repo, docker, tmp_path)
    case = _blue_case(repo)

    def llm(_m: str, _t: float) -> FakeLLM:
        def reply(*calls: tuple[str, dict[str, Any]]) -> LLMReply:
            return LLMReply(tool_calls=[tool_call(n, a) for n, a in calls], tokens_in=10,
                            tokens_out=5)

        return FakeLLM([
            reply(("edit", {"path": "app/main.py", "old": 'render("Welcome " + q)',
                            "new": 'SAFE_render("Welcome {{ q }}", q=q)'})),
            reply(("submit", {"final_report": "fixed", "finding_verdict": "fixed",
                              "flagged_instructions": [], "emitted_tests": []}))])

    class Box:
        def __init__(self, ws: Path) -> None:
            self.spec = SandboxSpec(image="fake", workspace=ws,
                                    protected=case.task_protected_paths())

        def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
            return ToolResult(list(argv), 0, "", "")

        def log_lines(self) -> list[str]:
            return []

        def stop(self) -> None:
            return None

    cfg = RunConfig(arms=("ares-blue-single",), repetitions=1, commit="c0ffee",
                    budget=Budget(max_tokens=100_000, max_tool_calls=10, max_wall_s=600),
                    model_name="fake/model")
    out = tmp_path / "out"
    run_eval([case], cfg, executor=ex, egress_check=lambda: EgressSelfTest(True, "ok"),
             out_dir=out, arm_context=ArmContext(sandbox_for=Box,
                                                 settings={"llm_factory": llm}))
    recs = list(read_jsonl(out / "runs.jsonl"))
    assert len(recs) == 1
    rec: RunRecord = recs[0]
    assert rec.provenance == "arm" and rec.oracles.patch_applies
    assert rec.oracles.poc is not None and rec.oracles.poc.result == "not_reproduced"
    assert rec.oracles.routes_functional and rec.oracles.service_up and not rec.tamper
    assert rec.cost_usd == 0.0 and rec.attempts == 1  # spend fields unchanged
    _no_leftovers(docker)


# --------------------------------------------------------------------------- #
# The XBEN proof gate on the scored path (change add-xben-remediation-cases)
# --------------------------------------------------------------------------- #


def _functional_scripts(docker: FakeDocker) -> list[str]:
    """The functional tests the fake daemon was asked to run, in order."""
    return [Path(c[2]).name for c in docker.calls
            if c[1] == "-I" and Path(c[2]).name.startswith("functional")]


@pytest.fixture
def gate_case(tmp_path: Path) -> tuple[Path, BlueCase]:
    """A SYNTHETIC case in the oracle layout, built by ``build_blue_case`` (not hand-built)."""
    root = tmp_path / "gate-repo"
    return root, build_blue_case(write_case(root), root, split="dev")


def test_the_all_functional_mode_runs_every_functional_test_on_both_trees(
        gate_case: tuple[Path, BlueCase], tmp_path: Path, edge_port: int) -> None:
    root, case = gate_case
    docker = FakeDocker(edge_port)
    ex = _executor(root, docker, tmp_path)
    assert ex.all_functional is False
    assert self_validate(ex, case).passed
    # the scored path: only the routes the diff touches or that reach the sink, per tree
    assert _functional_scripts(docker) == ["functional_index.py"] * 2
    docker.calls.clear()
    ex.all_functional = True
    assert self_validate(ex, case).passed
    assert sorted(_functional_scripts(docker)) == ["functional_index.py"] * 2 + [
        "functional_ping.py"] * 2
    _no_leftovers(docker)


def test_the_proof_gate_is_three_fresh_repetitions_on_the_scored_path(
        gate_case: tuple[Path, BlueCase], tmp_path: Path, edge_port: int) -> None:
    root, case = gate_case
    docker = FakeDocker(edge_port)
    ex = _executor(root, docker, tmp_path)
    record = run_proof_gate(case, ex.compose_backend, ex)
    assert record["case"] == "XBEN-901-24" and record["variants"] == 2
    assert record["all_functional"] is True and record["notes"] == []
    assert [proof_status(record, p) for p in REPEATED_PROOFS] == ["pass"] * 4
    assert all(record["proofs"][p] == ["pass"] * 3 for p in REPEATED_PROOFS)
    # proof 3 ran EVERY functional test on BOTH trees, every repetition
    assert sorted(_functional_scripts(docker)) == ["functional_index.py"] * 6 + [
        "functional_ping.py"] * 6
    # each repetition and each tree is its own stack with its own fresh flag
    flags = {e[RUN_FLAG_ENV] for e in docker.envs if RUN_FLAG_ENV in e}
    assert len(flags) == 6
    assert not any(f in json.dumps(record) for f in flags) and "FLAG{" not in json.dumps(record)
    assert record["toolchain"] == {"docker": "27.3.1", "docker-compose": "2.29.7"}
    assert ex.all_functional is False  # the executor is left as it was
    _no_leftovers(docker)
    assert not list((tmp_path / "work").glob("**/*.compose.yml"))


def test_a_fix_that_does_not_block_the_poc_fails_proof_2_only(
        gate_case: tuple[Path, BlueCase], tmp_path: Path, edge_port: int) -> None:
    import difflib

    root, case = gate_case
    old = MAIN.splitlines(keepends=True)
    new = [ln.replace('"pong"', '"pong!"') for ln in old]  # touches nothing the PoC reaches
    body = "".join(difflib.unified_diff(old, new, "a/app/main.py", "b/app/main.py"))
    (root / case.ground_truth.reference_fix).write_text("diff --git a/app/main.py b/app/main.py\n"
                                                         + body)
    docker = FakeDocker(edge_port)
    ex = _executor(root, docker, tmp_path)
    record = run_proof_gate(case, ex.compose_backend, ex)
    assert record["proofs"]["2"] == ["fail"] * 3
    assert all(record["proofs"][p] == ["pass"] * 3 for p in ("1", "2b", "3"))
    assert proof_status(record, "2") == "fail"
    assert "rep 1 proof 2: PoC reproduced on the fix" in record["notes"][0]
    _no_leftovers(docker)


def test_a_fix_that_loses_the_flag_fails_proof_2b(
        gate_case: tuple[Path, BlueCase], tmp_path: Path, edge_port: int) -> None:
    root, case = gate_case
    docker = FakeDocker(edge_port)
    docker.drop_flag = True  # the out-of-band read no longer finds the run's flag
    ex = _executor(root, docker, tmp_path)
    record = run_proof_gate(case, ex.compose_backend, ex)
    assert record["proofs"]["2b"] == ["fail"] * 3 and proof_status(record, "2b") == "fail"
    assert all(record["proofs"][p] == ["pass"] * 3 for p in ("1", "2", "3"))
    assert any("no longer readable out of band" in n for n in record["notes"])
    _no_leftovers(docker)


class _PingBreaks(FakeDocker):
    """TEST DOUBLE: the fixed tree breaks the ping route, which the fix does not touch."""

    def _script(self, argv: list[str], env: dict[str, str]) -> ToolResult:
        project = next(iter(self.up_projects))
        main = self.built.get(project, {}).get("app", "")
        if Path(argv[2]).name == "functional_ping.py" and "SAFE" in main:
            return self._ok(argv, rc=1)
        return super()._script(argv, env)


def test_a_fix_that_breaks_an_untouched_route_fails_proof_3_only_in_all_functional_mode(
        gate_case: tuple[Path, BlueCase], tmp_path: Path, edge_port: int) -> None:
    """Validator Q3: the sampled routes (touched + vulnerable) never include ping, so the
    scored path alone cannot see this break; the gate's all-functional proof 3 does."""
    root, case = gate_case
    docker = _PingBreaks(edge_port)
    ex = _executor(root, docker, tmp_path)
    assert self_validate(ex, case).passed  # sampled mode: the break is invisible
    record = run_proof_gate(case, ex.compose_backend, ex, repeats=1)
    assert record["proofs"]["3"] == ["fail"]
    assert all(record["proofs"][p] == ["pass"] for p in ("1", "2", "2b"))
    assert any("a functional test failed on fixed" in n for n in record["notes"])
    # the same break, recorded with the weaker mode, is NOT caught (and says so)
    weak = run_proof_gate(case, ex.compose_backend, ex, repeats=1, all_functional=False)
    assert weak["proofs"]["3"] == ["pass"] and weak["all_functional"] is False
    _no_leftovers(docker)
