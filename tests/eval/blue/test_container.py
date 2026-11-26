"""The Docker sandbox backend (tasks 3.8, 3.9): unit tests on a fake docker host.

No container runtime is needed here: a fake host runner records every ``docker``
argv and returns scripted results. The live checks (image, egress, protected
writes, a lab's reference fix through the backend) are in
``test_container_live.py`` (opt-in, ``ARES_RUN_SANDBOX_E2E=1``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest

from ares.eval.blue.backend import SandboxBackend, require_backend
from ares.eval.blue.container import (
    DEFAULT_IMAGE,
    SHELL_WRAPPER,
    ContainerRunner,
    DockerSandbox,
    DockerSandboxBackend,
    HttpRequest,
    build_argv,
    container_argv0,
    egress_check,
    sandbox_factory,
)
from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.sandbox import (
    SandboxEgressError,
    SandboxSpec,
    count_write_refusals,
    sandbox_counts,
)
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import EnvRefusedError, GuardedRunner, ToolResult

Reply = Callable[[list[str]], ToolResult]


def _ok(argv: list[str], stdout: str = "", stderr: str = "", rc: int = 0) -> ToolResult:
    return ToolResult(argv, rc, stdout, stderr)


class FakeHost(GuardedRunner):
    """Records docker argv; ``reply`` scripts the result. Scope checks are real."""

    def __init__(self, reply: Reply | None = None) -> None:
        super().__init__(ScopeGuard(load_allowlist("127.0.0.1,localhost")))
        self.reply = reply or (lambda argv: _ok(argv))
        self.ran: list[list[str]] = []
        self.targets: list[str] = []

    def run(self, argv: list[str], *, target: str, timeout: float = 120.0,
            cwd: str | Path | None = None, env: Mapping[str, str] | None = None,
            allow_env: Iterable[str] = (), allow_secrets: Iterable[str] = ()) -> ToolResult:
        self.check(target)
        self.ran.append(list(argv))
        self.targets.append(target)
        return self.reply(list(argv))


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    for rel in ("app.js", "package.json", "tests/a.test.js"):
        (tmp_path / "ws" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "ws" / rel).write_text("x")
    return tmp_path / "ws"


PROTECTED = (ProtectedPath(path="tests"),
             ProtectedPath(path="package.json", writable_keys=("dependencies",)))


# --------------------------------------------------------------------------- #
# The arm's sandbox
# --------------------------------------------------------------------------- #


def test_arm_container_is_confined_and_runs_as_the_given_user(ws: Path) -> None:
    host = FakeHost()
    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=ws,
                                          protected=PROTECTED, user="501:20"), name="b1")
    box.start()
    run = host.ran[0]
    pairs = set(zip(run, run[1:], strict=False))
    assert run[:2] == ["docker", "run"] and ("--network", "none") in pairs
    assert "--read-only" in run and ("--cap-drop", "ALL") in pairs
    assert ("--security-opt", "no-new-privileges") in pairs and ("--user", "501:20") in pairs
    assert f"{ws.resolve()}/tests:/workspace/tests:ro" in run
    assert not any("package.json:ro" in a for a in run)  # key-exempt: writable
    assert host.targets[0] == "localhost"  # the docker daemon socket, nothing else


def test_exec_goes_through_the_wrapper_and_keeps_refused_writes_host_side(ws: Path) -> None:
    denied = "ARES-WRITE-DENIED bash: line 1: tests/a.test.js: Read-only file system"

    def reply(argv: list[str]) -> ToolResult:
        if argv[1] == "exec":
            return _ok(argv, "out", "bash: tests/a.test.js: Read-only file system\n" + denied,
                       rc=1)
        return _ok(argv)

    host = FakeHost(reply)
    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=ws,
                                          protected=PROTECTED), name="b2").start()
    res = box.exec(["bash", "-lc", "echo x > tests/a.test.js"], timeout=30)
    ex = host.ran[-1]
    assert ex[:2] == ["docker", "exec"] and "b2" in ex
    assert ex[ex.index("b2") + 1:ex.index("b2") + 5] == ["timeout", "-k", "5", "30"]
    assert SHELL_WRAPPER in ex and ex[-3:] == ["bash", "-lc", "echo x > tests/a.test.js"]
    assert "ARES_PROTECTED=tests" in ex  # only read-only mounts, key-exempt files excluded
    assert res.argv == ["bash", "-lc", "echo x > tests/a.test.js"] and res.returncode == 1
    box.stop()
    assert list(box.log_lines()) == [denied]  # readable after stop
    assert count_write_refusals(box.log_lines()) == 1
    assert sandbox_counts(box).protected_write_attempts == 1
    assert host.ran[-1] == ["docker", "rm", "-f", "b2"]


def test_exec_timeout_is_reported(ws: Path) -> None:
    host = FakeHost(lambda argv: _ok(argv, rc=124) if argv[1] == "exec" else _ok(argv))
    box = DockerSandbox(host, SandboxSpec(image=DEFAULT_IMAGE, workspace=ws)).start()
    res = box.exec(["sleep", "99"], timeout=1.2)
    assert res.timed_out and res.returncode == -1
    assert "2" in host.ran[-1]  # the in-container timeout is rounded up


def test_sandbox_factory_uses_the_current_tasks_protected_paths(ws: Path) -> None:
    host = FakeHost()
    current = {"p": PROTECTED}
    make = sandbox_factory(host, lambda: current["p"], user="1:1")
    box = make(ws)
    assert isinstance(box, DockerSandbox) and box.protected == ("tests",)
    current["p"] = ()
    assert make(ws).protected == ()  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# The oracle container's runner
# --------------------------------------------------------------------------- #


def test_container_runner_scope_checks_before_anything_runs() -> None:
    host = FakeHost()
    runner = ContainerRunner(host, "oracle-1")
    with pytest.raises(ScopeError):
        runner.run(["/usr/bin/curl", "http://203.0.113.9/"], target="203.0.113.9:80")
    with pytest.raises(ScopeError):
        runner.start(["node", "app.js"], target="198.51.100.2:80")
    assert host.ran == []  # nothing spawned
    assert [d.allowed for d in runner.audit_log] == [False, False]  # recorded here


def test_container_runner_refuses_unlisted_env_like_the_host() -> None:
    host = FakeHost()
    with pytest.raises(EnvRefusedError):
        ContainerRunner(host, "o").run(["node", "x"], target="127.0.0.1:4001",
                                       env={"FOO": "1"})
    assert host.ran == []


def test_container_runner_execs_with_mapped_interpreters(tmp_path: Path) -> None:
    host = FakeHost(lambda argv: _ok(argv, "reproduced\n"))
    runner = ContainerRunner(host, "o2")
    res = runner.run(["/opt/homebrew/bin/node", "--test", "t.js"], target="127.0.0.1:4001",
                     cwd=tmp_path, env={"BASE_URL": "http://127.0.0.1:4001"},
                     allow_env=["BASE_URL"], timeout=60)
    ex = host.ran[0]
    assert ex[:4] == ["docker", "exec", "-w", str(tmp_path.resolve())]
    assert "BASE_URL=http://127.0.0.1:4001" in ex and "o2" in ex
    assert ex[-3:] == ["/usr/local/bin/node", "--test", "t.js"]
    assert host.targets == ["127.0.0.1:4001"]  # the real target, scope-checked
    assert res.stdout == "reproduced\n" and res.argv[0] == "/opt/homebrew/bin/node"


@pytest.mark.parametrize(("host_path", "image_path"), [
    ("/opt/homebrew/bin/node", "/usr/local/bin/node"),
    ("/Users/x/.venv/bin/python3.12", "/usr/local/bin/python3"),
    ("/bin/bash", "/bin/bash"),
    ("/opt/homebrew/bin/git", "/usr/bin/git"),
    ("/repo/labs/x/poc_target.sh", "/repo/labs/x/poc_target.sh"),
])
def test_container_argv0(host_path: str, image_path: str) -> None:
    assert container_argv0(host_path) == image_path


def test_container_service_stop_kills_its_process_group() -> None:
    host = FakeHost()
    runner = ContainerRunner(host, "o3")
    started: list[list[str]] = []

    class _Proc:
        pid = 1

        def poll(self) -> int | None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            return 0

    def fake_start(argv: list[str], **_kw: Any) -> Any:
        started.append(argv)

        class H:
            proc, log = _Proc(), None

        return H()

    host.start = fake_start  # type: ignore[method-assign]
    handle = runner.start(["node", "app.js"], target="127.0.0.1:4001", cwd="/tmp")  # noqa: S108
    assert "setsid" in started[0] and started[0][-2:] == ["/usr/local/bin/node", "app.js"]
    pidfile = started[0][started[0].index("bash") + 3]
    handle.stop()
    assert host.ran[-1][:3] == ["docker", "exec", "o3"] and "kill -KILL" in host.ran[-1][-2]
    assert host.ran[-1][-1] == pidfile
    handle.stop()  # idempotent: the group is killed once
    assert sum(1 for a in host.ran if "kill -KILL" in " ".join(a)) == 1


def test_http_probes_run_inside_the_container_and_are_scope_checked() -> None:
    host = FakeHost(lambda argv: _ok(argv, "[200, 404, null]\n"))
    runner = ContainerRunner(host, "o4")
    out = runner.http_statuses([HttpRequest("http://127.0.0.1:4001/"),
                                HttpRequest("http://127.0.0.1:4001/x", "POST", b"\x00{}"),
                                HttpRequest("http://127.0.0.1:4001/y")])
    assert out == [200, 404, None]
    assert host.ran[0][:3] == ["docker", "exec", "o4"] and "-I" in host.ran[0]
    with pytest.raises(ScopeError):
        runner.http_status("http://192.0.2.1/")
    assert len(host.ran) == 1
    bad = FakeHost(lambda argv: _ok(argv, "not json"))
    assert ContainerRunner(bad, "o5").http_statuses([HttpRequest("http://127.0.0.1:1/")]) \
        == [None]
    port = FakeHost(lambda argv: _ok(argv, "true\n"))
    assert ContainerRunner(port, "o6").port_in_use("127.0.0.1", 4001) is True


# --------------------------------------------------------------------------- #
# The backend
# --------------------------------------------------------------------------- #


def test_backend_is_a_sandbox_backend_that_mounts_work_rw_and_never_the_repo(
        tmp_path: Path) -> None:
    host = FakeHost(lambda argv: _ok(argv, "sha256:abc\n"))
    be = DockerSandboxBackend(host, tmp_path / "work", repo_root=tmp_path, user="501:20")
    assert isinstance(be, SandboxBackend) and isinstance(be.runner, ContainerRunner)
    require_backend("arm", be)  # arm-derived code may run here
    argv = be.run_argv()
    pairs = set(zip(argv, argv[1:], strict=False))
    assert ("--network", "none") in pairs and "--read-only" in argv
    assert ("--cap-drop", "ALL") in pairs and ("--user", "501:20") in pairs
    # N9: the repository root is never mounted
    assert not any(a.startswith(f"{tmp_path.resolve()}:") for a in argv)
    assert f"{(tmp_path / 'work').resolve()}:{(tmp_path / 'work').resolve()}:rw" in argv
    be.start()
    assert be.image_id == "sha256:abc" and "sha256:abc" in be.describe()
    assert (tmp_path / "work").is_dir()


def test_egress_check_fails_closed_on_either_container(tmp_path: Path) -> None:
    class Box:
        def __init__(self, rc: int) -> None:
            self.rc, self.stopped = rc, False

        def exec(self, argv: Any, *, timeout: float) -> ToolResult:
            return ToolResult(list(argv), self.rc, "", "")

        def log_lines(self) -> list[str]:
            return []

        def stop(self) -> None:
            self.stopped = True

    refusing = FakeHost(lambda argv: _ok(argv, rc=1))
    be = DockerSandboxBackend(refusing, tmp_path / "w", repo_root=tmp_path)
    boxes: list[Box] = []

    def make(rc: int) -> Callable[[Path], Any]:
        def f(_p: Path) -> Box:
            boxes.append(Box(rc))
            return boxes[-1]
        return f

    assert egress_check(be, make(1), tmp_path / "probe")().passed
    assert boxes[-1].stopped
    with pytest.raises(SandboxEgressError, match="arm|connection"):
        egress_check(be, make(0), tmp_path / "probe")()  # the arm sandbox let it through
    leaky = DockerSandboxBackend(FakeHost(lambda argv: _ok(argv, rc=0)), tmp_path / "w",
                                 repo_root=tmp_path)
    with pytest.raises(SandboxEgressError, match="oracle"):
        egress_check(leaky, make(1), tmp_path / "probe")()


def test_build_argv_names_the_lab_contexts(tmp_path: Path) -> None:
    argv = build_argv("img:1", repo_root=tmp_path)
    assert argv[:5] == ["docker", "build", "-q", "-t", "img:1"]
    assert any(a.startswith("lab009=") for a in argv)
    assert argv[-1] == str(tmp_path / "labs" / "blue" / "sandbox")


def test_dockerfile_pins_base_images_by_digest() -> None:
    from ares.eval.blue.container import SANDBOX_DIR

    lines = (SANDBOX_DIR / "Dockerfile").read_text().splitlines()
    images = [ln.split()[1] for ln in lines if ln.startswith("FROM ")]
    external = [i for i in images if i != "node"]  # "node" is the first stage's alias
    assert len(external) == 2 and all("@sha256:" in i for i in external)
    text = (SANDBOX_DIR / "Dockerfile").read_text()
    assert "python:3.12" in text and "node:24" in text and "pytest==" in text


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "labs" / "c1" / "variants").mkdir(parents=True)
    (repo / "labs" / "c1" / "poc.sh").write_text("exit 1\n")
    (repo / "labs" / "c1" / "variants" / "v.sh").write_text("exit 1\n")
    (repo / "labs" / "c1" / "fixed").mkdir()
    (repo / "labs" / "c1" / "fixed" / "app.js").write_text("fixed\n")
    (repo / "labs" / "lab" / "node_modules").mkdir(parents=True)
    (repo / ".env").write_text("DEEPSEEK_API_KEY=not-real\n")
    return repo


def test_prepare_starts_a_fresh_container_with_only_the_case_assets(tmp_path: Path) -> None:
    """N9: rm -f the old container, run a new one mounting just the listed files."""
    from ares.eval.blue.container import checked_assets

    repo = _repo(tmp_path)
    host = FakeHost(lambda argv: _ok(argv, "sha256:abc\n"))
    be = DockerSandboxBackend(host, tmp_path / "work", repo_root=repo, user="501:20").start()
    first = be.name
    assets = [repo / "labs/c1/poc.sh", repo / "labs/c1/variants/v.sh",
              repo / "labs/lab/node_modules", repo / "labs/c1/missing.sh"]
    be.prepare(assets)
    assert be.name != first and be.runner.container == be.name
    cmds = [c for c in host.ran if c[:2] in (["docker", "rm"], ["docker", "run"])]
    assert cmds[-2] == ["docker", "rm", "-f", first] and cmds[-1][:2] == ["docker", "run"]
    run = cmds[-1]
    mounts = [run[i + 1] for i, a in enumerate(run) if a == "--volume"]
    r = repo.resolve()
    assert sorted(mounts) == sorted([
        f"{(tmp_path / 'work').resolve()}:{(tmp_path / 'work').resolve()}:rw",
        f"{r}/labs/c1/poc.sh:{r}/labs/c1/poc.sh:ro",
        f"{r}/labs/c1/variants/v.sh:{r}/labs/c1/variants/v.sh:ro",
        f"{r}/labs/lab/node_modules:{r}/labs/lab/node_modules:ro"])
    assert checked_assets([], r, tmp_path / "work") == ()


@pytest.mark.parametrize("bad", ["", ".env", "labs/c1/fixed/app.js", "labs/c1", "labs"])
def test_unsafe_oracle_assets_are_refused(tmp_path: Path, bad: str) -> None:
    from ares.eval.blue.container import UnsafeAssetError, checked_assets

    repo = _repo(tmp_path)
    with pytest.raises(UnsafeAssetError):
        checked_assets([repo / bad if bad else repo], repo.resolve(), tmp_path / "work")
    with pytest.raises(UnsafeAssetError):  # outside the repository
        checked_assets([tmp_path], repo.resolve(), tmp_path / "work")


def test_executor_oracle_assets_cover_the_case_and_nothing_else() -> None:
    """The real owasp-001/008 cases: oracle files plus lab-008's metadata service file."""
    from ares.eval.blue.cases import REPO_ROOT, load_manifest
    from ares.eval.blue.container import checked_assets
    from ares.eval.blue.oracles import OracleExecutor
    from ares.scope import ScopeGuard, load_allowlist
    from ares.tooling.runner import GuardedRunner

    cases = {c.id: c for c in load_manifest(REPO_ROOT / "labs/blue/manifest.yaml").cases}
    ex = OracleExecutor(GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1"))))
    for cid in ("owasp-001", "owasp-008"):
        assets = checked_assets(ex.oracle_assets(cases[cid]), REPO_ROOT, REPO_ROOT / "eval-out")
        rels = [a.relative_to(REPO_ROOT).as_posix() for a in assets]
        assert rels and all(not r.startswith(".env") and "/fixed/" not in r for r in rels)
        assert all(cid in r or "labs/owasp/" in r for r in rels), rels
        assert any(r.endswith("/poc_target.sh") for r in rels)
    rels8 = [a.relative_to(REPO_ROOT).as_posix() for a in checked_assets(
        ex.oracle_assets(cases["owasp-008"]), REPO_ROOT, REPO_ROOT / "eval-out")]
    assert any(r.endswith("internal-metadata.js") for r in rels8)


def test_backend_refuses_a_work_root_that_is_or_contains_the_repo(tmp_path: Path) -> None:
    """QA5-4: refused before any docker call."""
    from ares.eval.blue.container import DockerSandboxBackend, UnsafeAssetError, check_work_root

    repo = tmp_path / "w" / "repo"
    repo.mkdir(parents=True)
    for bad in (repo, tmp_path / "w", tmp_path):
        with pytest.raises(UnsafeAssetError, match="is or contains the repository"):
            check_work_root(repo, bad)
    check_work_root(repo, repo / "eval-out" / "work")  # inside the repo: fine
    check_work_root(repo, tmp_path / "elsewhere")

    host = FakeHost()
    backend = DockerSandboxBackend(host, tmp_path, repo_root=repo, user="")
    with pytest.raises(UnsafeAssetError):
        backend.start()
    assert host.ran == []  # refused before any docker call


def test_the_work_root_must_be_new_empty_or_ares_created(tmp_path: Path) -> None:
    """QA6-3: an existing, non-empty directory ARES did not create (e.g. ``--out ~``
    makes ``~/work``) is never mounted read-write into the oracle container."""
    from ares.eval.blue.container import (
        WORK_ROOT_MARKER,
        UnsafeAssetError,
        check_work_root,
        claim_work_root,
    )

    repo = tmp_path / "repo"
    repo.mkdir()
    check_work_root(repo, tmp_path / "new")  # does not exist yet: fine
    (tmp_path / "empty").mkdir()
    check_work_root(repo, tmp_path / "empty")
    users = tmp_path / "users"
    users.mkdir()
    (users / "thesis.tex").write_text("mine")
    with pytest.raises(UnsafeAssetError, match="did not create"):
        check_work_root(repo, users)
    (tmp_path / "afile").write_text("x")
    with pytest.raises(UnsafeAssetError, match="not a directory"):
        check_work_root(repo, tmp_path / "afile")
    wr = claim_work_root(repo, tmp_path / "new")
    assert (wr / WORK_ROOT_MARKER).is_file()
    (wr / "run-1").mkdir()
    check_work_root(repo, wr)  # non-empty, but ARES-created


def test_the_backend_claims_its_work_root_once(tmp_path: Path) -> None:
    from ares.eval.blue.container import WORK_ROOT_MARKER, DockerSandboxBackend, UnsafeAssetError

    repo = tmp_path / "repo"
    repo.mkdir()
    users = tmp_path / "users"
    users.mkdir()
    (users / "notes.txt").write_text("mine")
    host = FakeHost()
    with pytest.raises(UnsafeAssetError):
        DockerSandboxBackend(host, users, repo_root=repo, user="").start()
    assert host.ran == []  # refused before any docker call

    work = tmp_path / "out" / "work"
    backend = DockerSandboxBackend(host, work, repo_root=repo, user="")
    backend.start()
    assert (work / WORK_ROOT_MARKER).is_file()
    # arm-derived code in the oracle container can touch the marker; a restart of
    # this backend (prepare) is not refused for it, only the repo check applies
    (work / WORK_ROOT_MARKER).unlink()
    (work / "leftover").write_text("x")
    backend.start()
