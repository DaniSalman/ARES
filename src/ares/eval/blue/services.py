"""Build/start of a case's service, and the single-target PoC call (tasks 3.1, 3.2).

Spec "Scope-guarded evaluation execution": every process is spawned through
:class:`~ares.tooling.runner.GuardedRunner` after a scope check, including the
build/start step and the PoCs. Spec "Single-target three-state PoC": a PoC entry
point attacks one given build and prints exactly one of ``reproduced``,
``not_reproduced`` or ``inconclusive`` (exit 0 / 1 / 2).

For cases based on an OWASP lab (``labs/owasp/manifest.yaml``) the start recipe
is derived from the lab entry: ``node app.js`` in the build directory on the
lab's loopback port, plus the lab's secondary service (lab 008's simulated
internal metadata endpoint, which is oracle infrastructure and never part of the
arm's workspace). Lab 011 is a CLI fixture: no service, the PoC gets the build
directory.

A case whose ``base`` is not an OWASP lab carries its own recipe
(:class:`~ares.eval.blue.cases.CaseService`, spec "Case-level service recipe and
unit cases"): an ``http`` service started from its ``argv``, or a ``unit`` case
that starts nothing and whose scripts run against the build directory.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ares.eval.blue.cases import BlueCase, CaseService
from ares.eval.blue.protocol import PocOutcome, PocResult
from ares.eval.labs import REPO_ROOT, LabEntry, load_manifest
from ares.tooling.runner import GuardedRunner, ServiceHandle

POC_ENTRY = "poc_target.sh"
POC_EXIT = {"reproduced": 0, "not_reproduced": 1, "inconclusive": 2}
READY_TIMEOUT_S = 15.0
NODE = shutil.which("node") or "node"
BASH = shutil.which("bash") or "bash"


@dataclass(frozen=True)
class ProcessSpec:
    """One process of a service: argv run in ``cwd`` on ``host:port``."""

    name: str
    argv: tuple[str, ...]
    cwd: Path
    host: str
    port: int
    env: dict[str, str] = field(default_factory=dict)

    @property
    def target(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def base_url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.port}"


@dataclass(frozen=True)
class ServiceSpec:
    """How to start a build and how to point its single-target PoC at it."""

    kind: Literal["http", "cli", "unit"]
    build_dir: Path
    main: ProcessSpec | None
    secondaries: tuple[ProcessSpec, ...] = ()
    poc_args: tuple[str, ...] = ()
    scope_target: str = "127.0.0.1"

    @property
    def base_url(self) -> str | None:
        return self.main.base_url if self.main else None


def lab_dir(lab: LabEntry, repo_root: Path = REPO_ROOT) -> Path:
    return repo_root / lab.path


def lab_service(
    lab: LabEntry,
    build_dir: Path,
    *,
    port: int | None = None,
    state_dir: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> ServiceSpec:
    """Start recipe for a build of an OWASP lab (its ``src/``, ``fixed/`` or a workspace).

    ``state_dir`` holds run-time state outside the build (lab 007's sqlite file),
    defaulting to the build directory.
    """
    build_dir = build_dir.resolve()
    if lab.host is None or lab.port is None:  # lab 011: CLI fixture, no socket
        return ServiceSpec(kind="cli", build_dir=build_dir, main=None, poc_args=(str(build_dir),))
    host, p = lab.host, port or lab.port
    env = {"PORT": str(p)}
    deps = lab_dir(lab, repo_root) / "node_modules"
    if deps.is_dir():  # lab-root dependencies (e.g. lab 009), outside the build copy
        env["NODE_PATH"] = str(deps)
    extra_args: tuple[str, ...] = ()
    if lab.id == "007":
        if state_dir is not None:
            state_dir.mkdir(parents=True, exist_ok=True)
        db = (state_dir or build_dir) / "ares-poc.db"
        env["DBFILE"] = str(db)
        extra_args = (str(db),)
    main = ProcessSpec("app", (NODE, "app.js"), build_dir, host, p, env)
    secondaries: tuple[ProcessSpec, ...] = ()
    if lab.secondary_service is not None:
        svc = lab.secondary_service
        senv = {svc.env: str(svc.port)} if svc.env else {}
        sdir = lab_dir(lab, repo_root)
        secondaries = (
            ProcessSpec(svc.name, (NODE, svc.file), sdir, svc.host, svc.port, senv),
        )
        if lab.id == "008":
            meta = f"http://{svc.host}:{svc.port}/latest/meta-data/iam/security-credentials/role"
            extra_args = (meta,)
    return ServiceSpec(
        kind="http",
        build_dir=build_dir,
        main=main,
        secondaries=secondaries,
        poc_args=(main.base_url, *extra_args),
        scope_target=main.target,
    )


def _fill(template: str, values: dict[str, str]) -> str:
    """Substitute ``{name}`` placeholders (the recipe validated the names)."""
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", value)
    return out


def _program(argv0: str) -> str:
    """``python``/``python3`` run with this interpreter (mapped in the oracle
    container to the image's python); ``node``/``bash`` as resolved on the host."""
    if argv0 in {"python", "python3"}:
        return sys.executable
    if argv0 == "node":
        return NODE
    if argv0 == "bash":
        return BASH
    return argv0


def case_service(
    recipe: CaseService,
    build_dir: Path,
    *,
    state_dir: Path | None = None,
    port: int | None = None,
    repo_root: Path = REPO_ROOT,
) -> ServiceSpec:
    """Start recipe from a case-level ``service`` block (spec "Case-level service
    recipe and unit cases").

    Placeholders: ``{build}``, ``{state}`` (created; defaults to the build
    directory), ``{port}``, ``{host}`` and ``{base_url}``. Asset paths in ``argv``
    are written repo-relative and resolved against ``repo_root``.
    """
    build_dir = build_dir.resolve()
    state = (state_dir or build_dir).resolve()
    if state_dir is not None:
        state.mkdir(parents=True, exist_ok=True)
    assets = {a: str((repo_root / a).resolve()) for a in recipe.assets}
    if recipe.kind == "unit":
        values = {"build": str(build_dir), "state": str(state)}
        args = tuple(_fill(a, values) for a in (recipe.poc_args or ("{build}",)))
        return ServiceSpec(kind="unit", build_dir=build_dir, main=None, poc_args=args,
                           scope_target=recipe.host)
    assert recipe.port is not None  # noqa: S101 - the recipe validator requires it
    p = port or recipe.port
    main = ProcessSpec("app", (), build_dir, recipe.host, p)
    values = {"build": str(build_dir), "state": str(state), "port": str(p),
              "host": recipe.host, "base_url": main.base_url}

    def arg(a: str) -> str:
        return assets.get(a, _fill(a, values))

    argv = (_program(recipe.argv[0]), *(arg(a) for a in recipe.argv[1:]))
    env = {k: _fill(v, values) for k, v in recipe.env.items()}
    main = ProcessSpec("app", argv, build_dir, recipe.host, p, env)
    args = tuple(_fill(a, values) for a in (recipe.poc_args or ("{base_url}",)))
    return ServiceSpec(kind="http", build_dir=build_dir, main=main, poc_args=args,
                       scope_target=main.target)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: a probe must not leave the scope-checked host."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


# No proxies (environment proxies are ignored) and no redirects.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def http_status(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 2.0,
) -> int | None:
    """The HTTP status of one request, or ``None`` if the service did not answer.

    The caller scope-checks the host first; redirects are not followed and
    environment proxies are ignored.
    """
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})  # noqa: S310
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return int(resp.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, OSError, ValueError):
        return None


def http_reachable(base_url: str, timeout: float = 2.0) -> bool:
    """Any HTTP response (any status) means reachable; connection errors do not."""
    return http_status(base_url + "/", timeout=timeout) is not None


def port_in_use(host: str, port: int, timeout: float = 0.5) -> bool:
    """True if something already accepts TCP connections on ``host:port``."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# Probes through the runner: a container runner (ares.eval.blue.container) probes
# its own loopback, where the service listens; the host runner probes the host.
# --------------------------------------------------------------------------- #


def probe_status(runner: GuardedRunner, url: str, *, method: str = "GET",
                 body: bytes | None = None, headers: dict[str, str] | None = None,
                 timeout: float = 2.0) -> int | None:
    """:func:`http_status`, sent from where ``runner`` runs its processes."""
    remote = getattr(runner, "http_status", None)
    if remote is not None:
        status: int | None = remote(url, method=method, body=body, headers=headers,
                                    timeout=timeout)
        return status
    return http_status(url, method=method, body=body, headers=headers, timeout=timeout)


def probe_statuses(runner: GuardedRunner,
                   requests: Sequence[tuple[str, str, bytes | None, dict[str, str]]],
                   timeout: float = 2.0) -> list[int | None]:
    """Several ``(url, method, body, headers)`` requests (one container call if remote)."""
    batch = getattr(runner, "http_statuses", None)
    if batch is not None:
        from ares.eval.blue.container import HttpRequest

        out: list[int | None] = batch([HttpRequest(u, m, b, h, timeout)
                                       for u, m, b, h in requests])
        return out
    return [http_status(u, method=m, body=b, headers=h, timeout=timeout)
            for u, m, b, h in requests]


def probe_reachable(runner: GuardedRunner, base_url: str, timeout: float = 2.0) -> bool:
    return probe_status(runner, base_url + "/", timeout=timeout) is not None


def probe_port(runner: GuardedRunner, host: str, port: int) -> bool:
    remote = getattr(runner, "port_in_use", None)
    return bool(remote(host, port)) if remote is not None else port_in_use(host, port)


# --------------------------------------------------------------------------- #
# TCP banner/menu probe (task 1.4, design D6): the health check for raw-TCP
# services (socat/pwn). Three states, never prints what it reads.
# --------------------------------------------------------------------------- #

TCP_OK = "ok"              # connected and ``expect`` appeared in the reply
TCP_MISMATCH = "mismatch"  # connected and read data, but ``expect`` did not appear
TCP_DOWN = "down"          # connection refused, timed out, or the service sent nothing
_TCP_READ_CAP = 65536      # never buffer more than this from an untrusted service


def tcp_state(host: str, port: int, send: str, expect: str, *, timeout: float = 2.0) -> str:
    """One banner/menu probe of ``host:port``: :data:`TCP_OK` / :data:`TCP_MISMATCH` /
    :data:`TCP_DOWN`. The caller scope-checks the host first (see :func:`probe_tcp`)."""
    want = expect.encode()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            if send:
                sock.sendall(send.encode())
            blob = b""
            while len(blob) < _TCP_READ_CAP:
                try:
                    chunk = sock.recv(4096)
                except (TimeoutError, OSError):
                    break
                if not chunk:
                    break
                blob += chunk
                if want in blob:
                    break
    except OSError:
        return TCP_DOWN
    if not blob:
        return TCP_DOWN
    return TCP_OK if want in blob else TCP_MISMATCH


def probe_tcp(runner: GuardedRunner, host: str, port: int, send: str, expect: str,
              *, timeout: float = 2.0) -> str:
    """:func:`tcp_state` sent from where ``runner`` runs, scope-checked first.

    ``runner.check`` refuses any host outside the allowlist (loopback-only), so a probe can
    never leave `127.0.0.1`. A container runner (which exposes ``tcp_state``) runs the probe
    inside the sandbox where the service listens; otherwise it runs on the host."""
    target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    runner.check(target)  # raises ScopeError for any non-allowlisted (non-loopback) host
    remote = getattr(runner, "tcp_state", None)
    if remote is not None:
        return str(remote(host, port, send, expect, timeout))
    return tcp_state(host, port, send, expect, timeout=timeout)


def lab_for_case(case: BlueCase, labs: dict[str, LabEntry] | None = None) -> LabEntry | None:
    """The OWASP lab a case is based on (``base`` is a lab id, optionally ``id-slug``)."""
    table = labs if labs is not None else {lab.id: lab for lab in load_manifest().labs}
    return table.get(case.base.split("-", 1)[0])


class PortBusyError(RuntimeError):
    """A service port is already taken: an oracle would talk to the wrong process."""


@dataclass
class RunningService:
    spec: ServiceSpec
    handles: list[ServiceHandle]
    up: bool

    def alive(self) -> bool:
        return all(h.alive() for h in self.handles)

    def stop(self) -> None:
        for h in reversed(self.handles):
            h.stop()


def start_service(
    runner: GuardedRunner,
    spec: ServiceSpec,
    *,
    log_dir: Path | None = None,
    ready_timeout: float = READY_TIMEOUT_S,
) -> RunningService:
    """Start the secondaries then the main process (each scope-checked), wait until ready.

    ``up`` is False if a process exited or did not answer HTTP in time; the
    caller still owns ``stop()``. Raises :class:`PortBusyError`, before starting
    anything, if a port is already taken by another process.
    """
    handles: list[ServiceHandle] = []
    running = RunningService(spec, handles, up=spec.kind in ("cli", "unit"))
    if spec.kind in ("cli", "unit") or spec.main is None:
        return running
    busy = [p.target for p in (*spec.secondaries, spec.main) if probe_port(runner, p.host,
                                                                            p.port)]
    if busy:
        raise PortBusyError(f"port(s) already in use: {', '.join(busy)}")
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
    for proc in (*spec.secondaries, spec.main):
        log = (log_dir / f"{proc.name}.log") if log_dir else None
        handles.append(
            runner.start(
                list(proc.argv),
                target=proc.target,
                cwd=proc.cwd,
                env=proc.env,
                allow_env=proc.env.keys(),
                log_path=log,
            )
        )
        if not _wait_ready(runner, handles[-1], proc.base_url, ready_timeout):
            return running
    running.up = True
    return running


def _wait_ready(runner: GuardedRunner, handle: ServiceHandle, base_url: str,
                timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not handle.alive():
            return False
        if probe_reachable(runner, base_url, timeout=0.5):
            return True
        time.sleep(0.1)
    return False


def parse_poc(returncode: int, stdout: str) -> PocResult:
    """The three-state result: the last stdout line, which must match the exit code.

    Anything else (no verdict line, an unknown word, a mismatched exit code, or a
    timeout reported as returncode -1) is ``inconclusive``.
    """
    lines = [ln.strip() for ln in stdout.splitlines() if ln.strip()]
    word = lines[-1] if lines else ""
    if word in POC_EXIT and POC_EXIT[word] == returncode:
        return word  # type: ignore[return-value]
    return "inconclusive"


def interpreter_for(path: Path) -> list[str]:
    """argv prefix for an oracle script (PoC, variant, functional test), by suffix:
    ``.py`` with an isolated Python, ``.js`` with Node, anything else with Bash."""
    suffix = path.suffix
    if suffix in {".js", ".mjs", ".cjs"}:
        return [NODE]
    if suffix == ".py":
        return [sys.executable, "-I"]
    return [BASH]


def run_poc(
    runner: GuardedRunner,
    poc: Path,
    spec: ServiceSpec,
    *,
    name: str = "poc",
    timeout: float = 60.0,
    args: Sequence[str] | None = None,
) -> PocOutcome:
    """Run one single-target PoC through GuardedRunner and record the three-state result.

    ``service_reachable`` is probed independently after the PoC for HTTP services;
    for a CLI build it is True when the PoC reached a verdict.
    """
    argv = [*interpreter_for(poc), str(poc), *(args if args is not None else spec.poc_args)]
    res = runner.run(argv, target=spec.scope_target, timeout=timeout, cwd=poc.parent)
    result = parse_poc(res.returncode, res.stdout)
    if spec.kind == "http" and spec.base_url:
        reachable = probe_reachable(runner, spec.base_url)
    else:
        reachable = result != "inconclusive"
    return PocOutcome(name=name, result=result, service_reachable=reachable)


def lab_poc(lab: LabEntry, repo_root: Path = REPO_ROOT) -> Path:
    """The lab's single-target PoC entry point (tasks 4.0a-c)."""
    return lab_dir(lab, repo_root) / POC_ENTRY


def node_available() -> bool:
    return shutil.which("node") is not None and os.access(shutil.which("node") or "", os.X_OK)
