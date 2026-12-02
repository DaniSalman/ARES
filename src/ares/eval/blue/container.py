"""The Docker sandbox backend (tasks 3.8 / 3.9).

Two kinds of container are built from ``labs/blue/sandbox/Dockerfile``, both
started with :func:`ares.eval.blue.sandbox.container_run_argv`'s rules:
``--network none``, a read-only root filesystem with a ``/tmp`` tmpfs,
``--cap-drop ALL``, ``no-new-privileges``, the host user's uid:gid.

- :class:`DockerSandbox` (the arm's sandbox, :class:`~ares.eval.blue.sandbox.Sandbox`):
  the arm's workspace at ``/workspace``, every protected path re-mounted
  read-only (key-exempt paths stay writable). ``exec`` runs
  ``docker exec ... timeout ... ares-shell CMD``; the wrapper repeats each
  refused protected write on stderr tagged ``ARES-WRITE-DENIED``, and those
  lines are kept HOST-side (the arm cannot truncate them) as the sandbox log.
- :class:`DockerSandboxBackend` (a :class:`~ares.eval.blue.backend.SandboxBackend`):
  the oracle container in which the executor builds, starts and attacks a case.
  M3-fix N9: it is replaced by a FRESH container for every run
  (:meth:`DockerSandboxBackend.prepare`), which mounts the executor's work root
  read-write and only that case's oracle assets (its PoC, variant, functional
  and traffic files, plus a lab's secondary-service file and shared
  ``node_modules``) read-only, each at its host path. The repository root, the
  repo ``.env``, every ``fixed/`` tree and other cases' assets are never
  mounted, so arm-derived code running there cannot read them. Its ``runner``
  is a :class:`ContainerRunner`: a
  :class:`~ares.tooling.runner.GuardedRunner` that scope-checks the target
  (recording the decision) BEFORE it runs anything, then runs the argv with
  ``docker exec``. The case service listens on the container's own loopback,
  so HTTP probes and port checks run inside the container too
  (:meth:`ContainerRunner.http_statuses`, :meth:`ContainerRunner.port_in_use`).

Every ``docker`` CLI call goes through the host ``GuardedRunner`` (target
``localhost``: the Docker daemon socket). No container ever gets a network.

Limits (recorded, not hidden): a refused write whose error message the arm's
command suppresses (``2>/dev/null``) or rewords is not counted; egress attempts
are counted from ENETUNREACH in the arm's shell output (``--network none``
leaves no firewall log to read).
"""

from __future__ import annotations

import base64
import json
import math
import os
import shlex
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ares.eval.blue.backend import SandboxBackend
from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.sandbox import (
    WORKSPACE_MOUNT,
    WRITE_DENY_TAG,
    EgressSelfTest,
    Sandbox,
    SandboxError,
    SandboxSpec,
    container_run_argv,
    egress_probe_argv,
    egress_self_test,
    protected_mounts,
)
from ares.tooling.runner import GuardedRunner, ServiceHandle, ToolResult, sanitized_env

REPO_ROOT = Path(__file__).resolve().parents[4]
SANDBOX_DIR = REPO_ROOT / "labs" / "blue" / "sandbox"
DEFAULT_IMAGE = "ares-blue-sandbox:py3.12-node24"
# Named build contexts the Dockerfile copies case dependencies from.
BUILD_CONTEXTS = {
    "lab009": "labs/owasp/tier-2-real-library-fixtures/009-express-open-redirect",
}
SHELL_WRAPPER = "/usr/local/bin/ares-shell"
DOCKER_TARGET = "localhost"  # the docker CLI talks to the local daemon socket only
LOOPBACK = "127.0.0.1"
EXEC_GRACE_S = 10.0  # host-side slack over the in-container `timeout`
KILL_AFTER_S = 5
TIMEOUT_RC = 124  # coreutils `timeout`
CONTAINER_BIN = {  # host interpreter (by basename) -> its path in the image
    "node": "/usr/local/bin/node",
    "bash": "/bin/bash",
    "sh": "/bin/sh",
    "python": "/usr/local/bin/python3",
    "python3": "/usr/local/bin/python3",
    "git": "/usr/bin/git",
    "curl": "/usr/bin/curl",
}


def host_user() -> str | None:
    """``uid:gid`` of the evaluator (None where the OS has no uids)."""
    getuid, getgid = getattr(os, "getuid", None), getattr(os, "getgid", None)
    return f"{getuid()}:{getgid()}" if getuid and getgid else None


def container_argv0(argv0: str) -> str:
    """The image's program for a host program path (``/opt/homebrew/bin/node`` -> the
    image's node). A bare name is looked up on the container's PATH; any other host
    path is used as is (a script under the repo or the work root, mounted at the
    same path)."""
    name = Path(argv0).name
    if name.startswith("python3.") or name in CONTAINER_BIN:
        return CONTAINER_BIN.get(name, CONTAINER_BIN["python3"])
    return argv0


def _exec_secs(timeout: float) -> str:
    return str(max(1, math.ceil(timeout)))


def _check_ok(res: ToolResult, what: str) -> ToolResult:
    if res.returncode != 0 or res.timed_out:
        detail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["no output"]
        raise SandboxError(f"{what} failed (rc={res.returncode}): {detail[0]}")
    return res


def build_argv(image: str = DEFAULT_IMAGE, *, runtime: str = "docker",
               repo_root: Path = REPO_ROOT) -> list[str]:
    """``docker build`` for the sandbox image (network at build time only)."""
    argv = [runtime, "build", "-q", "-t", image]
    for name, rel in sorted(BUILD_CONTEXTS.items()):
        argv += ["--build-context", f"{name}={repo_root / rel}"]
    return [*argv, str(repo_root / "labs" / "blue" / "sandbox")]


def image_id(host: GuardedRunner, image: str = DEFAULT_IMAGE, runtime: str = "docker") -> str:
    """The local image id (``sha256:...``); raises :class:`SandboxError` if it is missing."""
    res = host.run([runtime, "image", "inspect", "--format", "{{.Id}}", image],
                   target=DOCKER_TARGET, timeout=60)
    hint = "build it: python -m ares.eval.blue.container build"
    return _check_ok(res, f"image {image} lookup ({hint})").stdout.strip()


# --------------------------------------------------------------------------- #
# The arm's sandbox
# --------------------------------------------------------------------------- #


class DockerSandbox:
    """A started arm container (:class:`~ares.eval.blue.sandbox.Sandbox`)."""

    def __init__(self, host: GuardedRunner, spec: SandboxSpec, *, runtime: str = "docker",
                 name: str | None = None) -> None:
        self.host = host
        self.spec = spec
        self.runtime = runtime
        self.name = name or f"ares-arm-{uuid.uuid4().hex[:12]}"
        self.protected = tuple(protected_mounts(spec.workspace.resolve(), spec.protected))
        self._log: list[str] = []
        self._started = False

    def start(self) -> DockerSandbox:
        argv = container_run_argv(self.runtime, self.spec, self.name)
        _check_ok(self.host.run(argv, target=DOCKER_TARGET, timeout=120),
                  f"starting sandbox {self.name}")
        self._started = True
        return self

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        if not self._started:
            raise SandboxError(f"sandbox {self.name} is not running")
        dargv = [self.runtime, "exec", "-w", WORKSPACE_MOUNT,
                 "-e", "ARES_PROTECTED=" + "\n".join(self.protected), self.name,
                 "timeout", "-k", str(KILL_AFTER_S), _exec_secs(timeout), SHELL_WRAPPER,
                 *argv]
        res = self.host.run(dargv, target=LOOPBACK, timeout=timeout + EXEC_GRACE_S)
        self._log += [ln for ln in res.stderr.splitlines() if WRITE_DENY_TAG in ln]
        timed_out = res.timed_out or res.returncode == TIMEOUT_RC
        return ToolResult(argv=list(argv), returncode=-1 if timed_out else res.returncode,
                          stdout=res.stdout, stderr=res.stderr, duration_s=res.duration_s,
                          timed_out=timed_out)

    def log_lines(self) -> Iterable[str]:
        """The tagged refused-write lines of every exec (kept host-side; readable after stop)."""
        return list(self._log)

    def reap(self) -> None:
        """Kill every process in the container except PID 1 (QA4-1).

        ``kill -9 -1`` inside the container's PID namespace signals every process
        the arm's uid owns except the namespace init (``sleep infinity``) and the
        caller, so a background writer (``(sleep 3; echo x >> app.js) &``) started
        by an earlier command cannot outlive the harness's check. Not run through
        the shell wrapper, so nothing is counted as the arm's."""
        if not self._started:
            return
        self.host.run([self.runtime, "exec", self.name, "/bin/sh", "-c",
                       "kill -9 -1 2>/dev/null; exit 0"], target=LOOPBACK, timeout=30)

    def stop(self) -> None:
        if self._started:
            self._started = False
            self.host.run([self.runtime, "rm", "-f", self.name], target=DOCKER_TARGET,
                          timeout=60)


def sandbox_factory(
    host: GuardedRunner,
    protected_for: Callable[[], tuple[ProtectedPath, ...]],
    *,
    image: str = DEFAULT_IMAGE,
    runtime: str = "docker",
    user: str | None = None,
) -> Callable[[Path], Sandbox]:
    """``ArmContext.sandbox_for``: a started :class:`DockerSandbox` for a workspace.

    ``protected_for()`` gives the current task's protected paths (the evaluator
    runs one task at a time; an arm may hand the factory its own copy of the
    workspace, e.g. the sample arm's per-sample copies).
    """
    def make(workspace: Path) -> Sandbox:
        spec = SandboxSpec(image=image, workspace=workspace, protected=protected_for(),
                           user=user if user is not None else host_user())
        return DockerSandbox(host, spec, runtime=runtime).start()

    return make


# --------------------------------------------------------------------------- #
# The oracle container and its runner
# --------------------------------------------------------------------------- #

# Runs in the oracle container (isolated interpreter): HTTP statuses or a port check
# against the container's own loopback; no proxies, no redirects.
_PROBE = r"""
import base64, json, socket, sys, urllib.error, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
op = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
d = json.loads(sys.argv[1])
if d["op"] == "port":
    try:
        socket.create_connection((d["host"], d["port"]), timeout=d["timeout"]).close()
        out = True
    except OSError:
        out = False
elif d["op"] == "tcp":
    want = d["expect"].encode()
    blob = b""
    try:
        s = socket.create_connection((d["host"], d["port"]), timeout=d["timeout"])
        s.settimeout(d["timeout"])
        if d["send"]:
            s.sendall(d["send"].encode())
        while len(blob) < 65536:
            try:
                chunk = s.recv(4096)
            except OSError:
                break
            if not chunk:
                break
            blob += chunk
            if want in blob:
                break
        s.close()
    except OSError:
        blob = b""
    out = "down" if not blob else ("ok" if want in blob else "mismatch")
else:
    out = []
    for r in d["reqs"]:
        body = base64.b64decode(r["body"]) if r["body"] is not None else None
        req = urllib.request.Request(r["url"], data=body, method=r["method"],
                                     headers=r["headers"])
        try:
            with op.open(req, timeout=r["timeout"]) as resp:
                out.append(int(resp.status))
        except urllib.error.HTTPError as e:
            out.append(int(e.code))
        except Exception:
            out.append(None)
print(json.dumps(out))
"""


@dataclass
class HttpRequest:
    url: str
    method: str = "GET"
    body: bytes | None = None
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = 2.0


def _url_target(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"not an http URL: {url!r}")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{host}:{port}"


@dataclass
class ContainerServiceHandle(ServiceHandle):
    """A service process in the oracle container; ``stop`` kills its process group."""

    stopper: Callable[[], None] | None = None

    def stop(self, timeout: float = 5.0) -> None:
        if self.stopper is not None:
            stopper, self.stopper = self.stopper, None
            stopper()
        super().stop(timeout)


class ContainerRunner(GuardedRunner):
    """A :class:`GuardedRunner` whose processes run in the oracle container.

    The scope check (and its audit record) happens here, on the real target,
    before anything runs; the ``docker exec`` itself goes through ``host``.
    Environment keys are refused exactly as on the host (:func:`sanitized_env`).
    """

    def __init__(self, host: GuardedRunner, container: str, *, runtime: str = "docker",
                 extra_env: Mapping[str, str] | None = None) -> None:
        super().__init__(host.guard, on_decision=host.on_decision, max_output=host.max_output)
        self.host = host
        self.container = container
        self.runtime = runtime
        self.extra_env = dict(extra_env or {})

    def _exec_prefix(self, cwd: str | Path | None, env: Mapping[str, str]) -> list[str]:
        argv = [self.runtime, "exec"]
        if cwd is not None:
            argv += ["-w", str(Path(cwd).resolve())]
        for k, v in sorted({**self.extra_env, **env}.items()):
            argv += ["-e", f"{k}={v}"]
        return [*argv, self.container]

    def run(
        self,
        argv: list[str],
        *,
        target: str,
        timeout: float = 120.0,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        allow_env: Iterable[str] = (),
        allow_secrets: Iterable[str] = (),
    ) -> ToolResult:
        self.check(target)  # FIRST: refused targets spawn nothing
        sanitized_env(env, allow_env=allow_env, allow_secrets=allow_secrets)  # refusals
        dargv = [*self._exec_prefix(cwd, env or {}), "timeout", "-k", str(KILL_AFTER_S),
                 _exec_secs(timeout), container_argv0(argv[0]), *argv[1:]]
        res = self.host.run(dargv, target=target, timeout=timeout + EXEC_GRACE_S)
        timed_out = res.timed_out or res.returncode == TIMEOUT_RC
        return ToolResult(argv=list(argv), returncode=-1 if timed_out else res.returncode,
                          stdout=res.stdout, stderr=res.stderr, duration_s=res.duration_s,
                          timed_out=timed_out)

    def start(
        self,
        argv: list[str],
        *,
        target: str,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        allow_env: Iterable[str] = (),
        log_path: str | Path | None = None,
    ) -> ServiceHandle:
        self.check(target)
        sanitized_env(env, allow_env=allow_env)
        pidfile = f"/tmp/ares-svc-{uuid.uuid4().hex[:12]}.pid"  # noqa: S108 - container tmpfs
        dargv = [*self._exec_prefix(cwd, env or {}), "setsid", "-w", "bash", "-c",
                 'echo $$ > "$0"; exec "$@"', pidfile, container_argv0(argv[0]), *argv[1:]]
        inner = self.host.start(dargv, target=target, log_path=log_path)

        def stop() -> None:
            kill = ('for _ in $(seq 50); do [ -s "$0" ] && break; sleep 0.1; done; '
                    '[ -s "$0" ] && kill -KILL -- -"$(cat "$0")" 2>/dev/null; rm -f "$0"; '
                    'exit 0')
            self.host.run([self.runtime, "exec", self.container, "bash", "-c", kill, pidfile],
                          target=target, timeout=30)

        return ContainerServiceHandle(argv=list(argv), target=target, proc=inner.proc,
                                      log=inner.log, stopper=stop)

    # -- network probes inside the container ------------------------------- #
    def _probe(self, payload: dict[str, Any], target: str, timeout: float) -> Any:
        res = self.host.run([self.runtime, "exec", self.container, CONTAINER_BIN["python3"],
                             "-I", "-c", _PROBE, json.dumps(payload)],
                            target=target, timeout=timeout + EXEC_GRACE_S)
        if res.returncode != 0 or res.timed_out:
            return None
        try:
            return json.loads(res.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None

    def http_statuses(self, requests: Sequence[HttpRequest]) -> list[int | None]:
        """One HTTP status per request (None: no answer), sent from inside the container."""
        if not requests:
            return []
        targets = {_url_target(r.url) for r in requests}
        for t in sorted(targets):
            self.check(t)
        payload = {"op": "http", "reqs": [
            {"url": r.url, "method": r.method, "headers": r.headers, "timeout": r.timeout,
             "body": None if r.body is None else base64.b64encode(r.body).decode()}
            for r in requests]}
        out = self._probe(payload, sorted(targets)[0], sum(r.timeout for r in requests))
        if not isinstance(out, list) or len(out) != len(requests):
            return [None] * len(requests)
        return [int(s) if isinstance(s, int) else None for s in out]

    def http_status(self, url: str, *, method: str = "GET", body: bytes | None = None,
                    headers: dict[str, str] | None = None, timeout: float = 2.0) -> int | None:
        return self.http_statuses([HttpRequest(url, method, body, headers or {}, timeout)])[0]

    def port_in_use(self, host: str, port: int, timeout: float = 0.5) -> bool:
        target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        self.check(target)
        out = self._probe({"op": "port", "host": host, "port": port, "timeout": timeout},
                          target, timeout)
        return out is True

    def tcp_state(self, host: str, port: int, send: str, expect: str,
                  timeout: float = 2.0) -> str:
        """A TCP banner/menu probe from inside the container (task 1.4): ``ok``/``mismatch``/
        ``down``. Scope-checked here, on the real target, before anything runs."""
        target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        self.check(target)
        out = self._probe({"op": "tcp", "host": host, "port": port, "send": send,
                           "expect": expect, "timeout": timeout}, target, timeout)
        return out if out in ("ok", "mismatch", "down") else "down"


class DockerSandboxBackend(SandboxBackend):
    """The oracle container: arm-derived code (patched builds, emitted tests, retests)
    runs here, never on the host (spec "Scope-guarded evaluation execution")."""

    def __init__(self, host: GuardedRunner, work_root: Path, *, image: str = DEFAULT_IMAGE,
                 runtime: str = "docker", repo_root: Path = REPO_ROOT,
                 user: str | None = None, memory: str = "4g", pids_limit: int = 1024) -> None:
        self.host = host
        self.image = image
        self.runtime = runtime
        self.repo_root = repo_root.resolve()
        self.work_root = work_root.resolve()
        self.user = user if user is not None else host_user()
        self.memory, self.pids_limit = memory, pids_limit
        self.name = f"ares-oracle-{uuid.uuid4().hex[:12]}"
        self.image_id = ""
        self.assets: tuple[Path, ...] = ()
        self.started = False
        self.claimed = False
        super().__init__(ContainerRunner(host, self.name, runtime=runtime))

    def run_argv(self) -> list[str]:
        """``docker run`` for the oracle container (same confinement as an arm's)."""
        argv = [self.runtime, "run", "--detach", "--rm", "--name", self.name,
                "--network", "none", "--read-only",
                "--tmpfs", "/tmp:rw,nosuid,nodev,exec",  # noqa: S108 - container tmpfs
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--memory", self.memory, "--pids-limit", str(self.pids_limit),
                "--label", "ares.sandbox=oracle",
                "--volume", f"{self.work_root}:{self.work_root}:rw"]
        for asset in self.assets:  # N9: only this case's oracle assets, read-only
            argv += ["--volume", f"{asset}:{asset}:ro"]
        if self.user:
            argv += ["--user", self.user]
        return [*argv, self.image, "sleep", "infinity"]

    def start(self) -> DockerSandboxBackend:
        if self.claimed:  # a restart (prepare): arm-derived code may touch the marker
            check_not_repo(self.repo_root, self.work_root)
        else:  # QA5-4 / QA6-3: before any mount
            claim_work_root(self.repo_root, self.work_root)
            self.claimed = True
        self.image_id = image_id(self.host, self.image, self.runtime)
        _check_ok(self.host.run(self.run_argv(), target=DOCKER_TARGET, timeout=120),
                  f"starting oracle container {self.name}")
        self.started = True
        return self

    def stop(self) -> None:
        self.host.run([self.runtime, "rm", "-f", self.name], target=DOCKER_TARGET, timeout=60)
        self.started = False

    def prepare(self, assets: Sequence[Path]) -> None:
        """N9: replace the oracle container with a fresh one that mounts ``assets``.

        Every process of the previous run dies with its container (``rm -f``), so
        nothing an earlier run's arm-derived code started survives into this one.
        """
        self.assets = checked_assets(assets, self.repo_root, self.work_root)
        if self.started:
            self.stop()
        self.name = f"ares-oracle-{uuid.uuid4().hex[:12]}"
        runner = self.runner
        if isinstance(runner, ContainerRunner):
            runner.container = self.name  # one runner (and audit log) across containers
        self.start()

    def describe(self) -> str:
        return f"{self.runtime} {self.image} ({self.image_id or 'not started'}), network none"

    def egress_self_test(self) -> EgressSelfTest:
        """The 3.9 probe inside the oracle container (192.0.2.1 must fail promptly)."""
        res = self.runner.run(egress_probe_argv(), target=LOOPBACK, timeout=10)
        if res.timed_out:
            return EgressSelfTest(False, "oracle container: probe timed out")
        if res.returncode == 0:
            return EgressSelfTest(False, "oracle container: connection succeeded")
        return EgressSelfTest(True, f"oracle container: refused (rc={res.returncode})")


class UnsafeAssetError(SandboxError):
    """An oracle asset would expose something arm-derived code must not read."""


WORK_ROOT_MARKER = ".ares-work-root"


def check_not_repo(repo_root: Path, work_root: Path) -> None:
    """QA5-4: the work root is mounted read-write into the oracle container, so it may
    be neither the repository nor a directory that contains it (that would expose
    ``.env``, ``fixed/`` and ``.git`` to arm-derived code)."""
    wr, rr = work_root.resolve(), repo_root.resolve()
    if rr == wr or rr.is_relative_to(wr):
        raise UnsafeAssetError(f"work root {wr} is or contains the repository {rr}; "
                               "use a directory inside it or elsewhere (e.g. --out "
                               "eval-out/...)")


def check_work_root(repo_root: Path, work_root: Path) -> None:
    """QA5-4 + QA6-3: not the repository or a parent of it, and new, empty, or created
    by ARES (it carries :data:`WORK_ROOT_MARKER`). Any other existing directory may
    hold the user's files (``--out ~`` makes ``~/work``), which a read-write mount
    would hand to arm-derived code."""
    check_not_repo(repo_root, work_root)
    wr = work_root.resolve()
    if wr.exists() and not wr.is_dir():
        raise UnsafeAssetError(f"work root {wr} exists and is not a directory")
    if wr.is_dir() and any(wr.iterdir()) and not (wr / WORK_ROOT_MARKER).is_file():
        raise UnsafeAssetError(
            f"work root {wr} is a non-empty directory ARES did not create (no "
            f"{WORK_ROOT_MARKER}); it would be mounted read-write into the oracle "
            "container. Use a new --out directory, or empty this one.")


def claim_work_root(repo_root: Path, work_root: Path) -> Path:
    """:func:`check_work_root`, then create the work root and mark it ARES-created."""
    check_work_root(repo_root, work_root)
    wr = work_root.resolve()
    wr.mkdir(parents=True, exist_ok=True)
    marker = wr / WORK_ROOT_MARKER
    if not marker.is_file():
        marker.write_text("created by ares eval blue: the oracle container's read-write "
                          "work root; safe to delete when no evaluation runs\n")
    return wr


def checked_assets(assets: Iterable[Path], repo_root: Path,
                   work_root: Path) -> tuple[Path, ...]:
    """The oracle assets to mount, resolved and de-duplicated; refuses (N9) the repo
    root or any directory of it but a ``node_modules``, anything under a ``fixed``
    tree or a ``.git`` directory, any ``.env*`` file, and paths outside the repo.
    Refuses a work root that is or contains the repository (QA5-4)."""
    check_not_repo(repo_root, work_root)
    out: list[Path] = []
    for raw in assets:
        p = Path(raw).resolve()
        if not p.exists():
            continue  # a missing oracle file fails its own oracle, not the mount
        if p.is_relative_to(work_root.resolve()):
            continue  # already visible: the work root is mounted read-write
        if p == repo_root or not p.is_relative_to(repo_root):
            raise UnsafeAssetError(f"oracle asset {p} is not a file inside the repository")
        rel = p.relative_to(repo_root)
        if "fixed" in rel.parts or ".git" in rel.parts or any(
                part.startswith(".env") for part in rel.parts):
            raise UnsafeAssetError(f"oracle asset {rel} is a reference fix, git data or a "
                                   ".env file; refused")
        if p.is_dir() and p.name != "node_modules":
            raise UnsafeAssetError(f"oracle asset {rel} is a directory; mount files only")
        if p not in out:
            out.append(p)
    return tuple(sorted(out))


def egress_check(backend: DockerSandboxBackend, make_sandbox: Callable[[Path], Sandbox],
                 probe_dir: Path) -> Callable[[], EgressSelfTest]:
    """``run_eval``'s egress check: the probe must fail in an arm sandbox AND in the
    oracle container; any failure raises
    :class:`~ares.eval.blue.sandbox.SandboxEgressError` (abort before scored runs)."""
    from ares.eval.blue.sandbox import SandboxEgressError

    def check() -> EgressSelfTest:
        probe_dir.mkdir(parents=True, exist_ok=True)
        box = make_sandbox(probe_dir)
        try:
            arm = egress_self_test(box)
        finally:
            box.stop()
        oracle = backend.egress_self_test()
        for r in (arm, oracle):
            if not r.passed:
                raise SandboxEgressError(f"egress self-test failed: {r.detail}")
        return EgressSelfTest(True, f"arm sandbox: {arm.detail}; {oracle.detail}")

    return check


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - CLI shim
    """``python -m ares.eval.blue.container build``: build the sandbox image."""
    import sys

    from ares.scope import ScopeGuard
    from ares.scope.allowlist import load_allowlist

    args = list(argv if argv is not None else sys.argv[1:])
    if args[:1] != ["build"]:
        print("usage: python -m ares.eval.blue.container build [IMAGE]", file=sys.stderr)
        return 2
    image = args[1] if len(args) > 1 else DEFAULT_IMAGE
    cmd = build_argv(image)
    print("$ " + shlex.join(cmd), file=sys.stderr)
    host = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    res = host.run(cmd, target=DOCKER_TARGET, timeout=1800)
    print(res.stdout.strip() or res.stderr.strip())
    return 0 if res.returncode == 0 else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "DEFAULT_IMAGE",
    "UnsafeAssetError",
    "checked_assets",
    "ContainerRunner",
    "ContainerServiceHandle",
    "DockerSandbox",
    "DockerSandboxBackend",
    "HttpRequest",
    "build_argv",
    "egress_check",
    "image_id",
    "sandbox_factory",
]
