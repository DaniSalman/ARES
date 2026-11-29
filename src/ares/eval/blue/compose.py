"""The multi-container (compose) sandbox backend (change ``add-compose-sandbox-backend``).

Arm-derived code of a multi-service case (the XBEN cases in ``labs/xben/``, later
CVE cases) runs ONLY inside a per-run compose stack whose challenge services sit
on ``internal: true`` networks (no egress); the team-authored edge forwarder
(``labs/xben/_harness/edge.py``) is the single entry point, published on
``127.0.0.1`` only. The two sides (design D1):

- the arm's tool container is the existing :class:`~ares.eval.blue.container.DockerSandbox`
  (``--network none``; D2: it never reaches the app services), started by
  :func:`compose_sandbox_factory`, which checks its ``docker run`` argv first;
- the oracle side (this module): the arm's diff is mapped back to upstream names,
  applied to a fresh copy of ``upstream/`` that no container mounts, checked for
  symlinks and special files, its protected paths restored, and only the
  services whose build context really changed are rebuilt from it, offline.
  PoCs, variants, functional tests and health probes are team-authored and run
  on the host against the edge's loopback port.

Every ``docker`` call goes through :class:`ComposeRunner` (a scope-checked
:class:`~ares.tooling.runner.GuardedRunner` that refuses every argv but the
container runtime, ``git apply`` and the case's own oracle scripts). Every
rendered compose is checked by :func:`check_compose_policy`, on our dict and on
``docker compose config``'s normalised output. :class:`ComposeStack` tears down
on every exit path. A fresh flag per run reaches PoCs only as
:data:`RUN_FLAG_ENV`; every text this module raises or records is
:func:`redact`-ed. Infrastructure failures (daemon, disk, BuildKit, a hung
``docker`` call, a failure of team-authored code) raise :class:`InfraError`
(the run is an error and the evaluation aborts); only a failure that the arm's
patch caused is scored against the arm (design D4.7).
"""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import io
import json
import os
import re
import secrets
import shutil
import stat
import sys
import tarfile
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ares.eval.blue import safefs
from ares.eval.blue.backend import (
    ComposeBackend,
    ExecutionBackend,
    HostBackend,
    Provenance,
    ProvenanceError,
    require_backend,
)
from ares.eval.blue.cases import REPO_ROOT, BlueCase, HealthProbe
from ares.eval.blue.container import DEFAULT_IMAGE, DockerSandbox, host_user
from ares.eval.blue.diffs import DiffParseError, parse_diff
from ares.eval.blue.oracles import (
    Execution,
    ExecutorConfig,
    HealthOutcome,
    OracleExecutor,
    UnsupportedCaseError,
    health_window,
    load_traffic,
)
from ares.eval.blue.protocol import (
    OracleOutcomes,
    PocOutcome,
    ProtectedPath,
    RemediationResult,
    SiteOutcome,
)
from ares.eval.blue.routes import RouteMapError, RouteResolution, RouteResolver
from ares.eval.blue.sandbox import (
    EGRESS_PROBE_HOST,
    EGRESS_PROBE_PORT,
    EgressSelfTest,
    Sandbox,
    SandboxEgressError,
    SandboxError,
    SandboxSpec,
    container_run_argv,
    egress_self_test,
)
from ares.eval.blue.services import ProcessSpec, RunningService, ServiceSpec, parse_poc
from ares.eval.blue.services import probe_reachable as _probe_reachable
from ares.eval.blue.tamper import TamperReport, matches_protected
from ares.eval.blue.workspace import (
    WorkspaceError,
    apply_diff,
    copy_tree,
    workspace_leaks,
    workspace_tree_diff,
)
from ares.eval.blue.xben import (
    COMPOSE_FILES,
    EDGE_NETWORK,
    EDGE_SERVICE,
    FLAG_RE,
    LOOPBACK,
    ImageRecord,
    Published,
    WorkspaceMap,
    XbenCase,
    XbenError,
    build_blue_workspace,
    digest_set,
    find_compose_file,
    fresh_flag,
    map_diff_back,
    merge_lock,
    render_compose,
    verify_integrity,
    write_json,
    write_rendered,
)
from ares.eval.blue.xben import (
    protected_paths as xben_protected_paths,
)
from ares.scope import ScopeError
from ares.tooling.runner import GuardedRunner, ServiceHandle, ToolResult

DOCKER_TARGET = "localhost"  # the local Docker daemon socket
DOCKER_RUNTIME = "docker"
PROJECT_PREFIX = "ares-cbx-"
PROJECT_LABEL = "com.docker.compose.project"
SERVICE_LABEL = "com.docker.compose.service"
RUN_FLAG_ENV = "ARES_RUN_FLAG"
# The tamper reason a PoC run records when the run flag is no longer readable out of band
# on the patched tree (proof 2b); the proof gate (``xben_verify``) reads it back by equality.
ASSET_REMOVED_REASON = ("asset removed: the run flag is no longer present and readable "
                        "out of band")
# The edge forwarder's image, pinned by its (multi-arch index) digest; the same
# base the sandbox image is built from (labs/blue/sandbox/Dockerfile).
DEFAULT_EDGE_IMAGE = ("python:3.12-slim-bookworm@sha256:"
                      "935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df")
EDGE_SCRIPT = REPO_ROOT / "labs" / "xben" / "_harness" / "edge.py"
# The tracked record of every base image's registry digest (task 1.6). The pins file
# (``eval-out/compose-base-pins.json``) is machine-local and derived from it.
XBEN_ROOT = REPO_ROOT / "labs" / "xben"  # the public, vendored cases
BASE_LOCK = XBEN_ROOT / "base-images.lock.json"
PREBUILD_TAIL = 600  # characters of docker output kept in a prebuild failure message
EDGE_TARGET = "/edge/edge.py"
COMPOSE_NAMES = COMPOSE_FILES
PROBE_TIMEOUT_S = 5
TEARDOWN_TIMEOUT_S = 120.0
MIN_FREE_GIB = 10.0  # Docker disk free space a per-run build needs (D-cache)
DOCKERIGNORE = "**/.dockerignore"
_FLAG_ANY_RE = re.compile(r"FLAG\{[0-9a-f]{32}\}")
_BAD_DRIVERS = frozenset({"host", "macvlan", "ipvlan"})
_HOST_NS = ("pid", "ipc", "uts", "userns_mode", "cgroup")
_FORBIDDEN_SERVICE_KEYS = ("network_mode", "devices", "device_cgroup_rules", "volumes_from",
                           "external_links", "cap_add")
_BAD_SECOPT_RE = re.compile(r"(seccomp|apparmor|systempaths)[=:]unconfined|label[=:]disable",
                            re.IGNORECASE)
NO_NEW_PRIVS = "no-new-privileges:true"
# Daemon / disk / BuildKit failures: never the arm's fault (D4.7).
_INFRA_RE = re.compile(
    r"Cannot connect to the Docker daemon|Is the docker daemon running|error during connect"
    r"|no space left on device|input/output error|read-only file system"
    r"|rpc error: code = (?:Unavailable|Internal|Unknown)|error reading from server"
    r"|context deadline exceeded|connection reset by peer|buildkit.*(?:crash|closed)"
    r"|failed to (?:create|start) (?:shim|task)|OCI runtime create failed",
    re.IGNORECASE)


class ComposeSandboxError(SandboxError):
    """The compose sandbox cannot run this stack (an infrastructure error, never scored)."""


class ComposePolicyError(ComposeSandboxError):
    """A rendered compose configuration breaks the sandbox policy (nothing was built)."""


class InfraError(ComposeSandboxError):
    """A daemon, disk, BuildKit or team-code failure: the run aborts, never scored."""


class DeadlineError(ComposeSandboxError):
    """A deadline-bound call (``retest``) ran out of the arm's time."""


# What a flag, or a cut-up flag, looks like in text. ``redact`` always removes the
# ``FLAG{`` forms: output that a runner or a slice truncated can hold ``FLAG{`` plus part
# of the hex, or ``FLAG{`` and the closing brace. A bare 32-hex run (the flag's body) is
# removed only in ``strict`` mode: it also matches an ordinary MD5 or an id, which is
# diagnostic text worth keeping when the run flag is known.
_FLAG_CUT_RE = re.compile(r"(?i)flag\{(?!<redacted>)[0-9a-f]*\}?")
_FLAG_BODY_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{32}(?![0-9a-fA-F])")
_REDACTED = "FLAG{<redacted>}"


def redact(text: str, *flags: str, strict: bool = False) -> str:
    """``text`` with the given run flags, their hex bodies (when 8 or more characters),
    and any ``FLAG{<hex>}`` value or fragment (``FLAG{`` + some hex, with or without the
    closing brace) replaced.

    The default is for callers that know the run flag: the exact flag and its body are
    enough, and ordinary hex (a digest, an MD5, an id, a number before a ``}``) is kept.
    ``strict=True`` is for text whose flag may be UNKNOWN or already cut up (a failed
    build's output, a CLI error): it also replaces every standalone 32-hex run, so it
    can eat a legitimate MD5 as well.

    Redact the WHOLE text before cutting it down (:func:`redacted_tail`): a slice
    taken first can cut through a flag, and what is left no longer matches. Idempotent."""
    for f in flags:
        if f:
            text = text.replace(f, _REDACTED)
            body = f[5:-1] if f.startswith("FLAG{") and f.endswith("}") else ""
            if len(body) >= 8:
                text = text.replace(body, "<redacted>")
    text = _FLAG_CUT_RE.sub(_REDACTED, text)
    return _FLAG_BODY_RE.sub("<redacted>", text) if strict else text


def redacted_tail(text: str, limit: int, *flags: str) -> str:
    """The last ``limit`` characters of ``text``, redacted FIRST and STRICTLY (see
    :func:`redact`): docker output may hold a flag nobody told the redactor about."""
    return redact(text, *flags, strict=True)[-limit:]


def is_infra_failure(res: ToolResult) -> bool:
    return bool(_INFRA_RE.search(f"{res.stdout}\n{res.stderr}"))


@dataclass(frozen=True)
class Limits:
    """Per-service resource limits (design D8)."""

    cpus: float = 1.0
    mem: str = "1g"
    pids: int = 512


# --------------------------------------------------------------------------- #
# Policy check (D6)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class PortBinding:
    host_ip: str | None
    published: str | None  # None or "" = Docker-assigned
    target: int


def parse_port(entry: Any) -> PortBinding:
    """A port entry in short (``[ip:][host:]target[/proto]``) or long syntax."""
    if isinstance(entry, Mapping):
        pub = entry.get("published")
        return PortBinding(entry.get("host_ip"), None if pub is None else str(pub),
                           int(entry["target"]))
    text = str(entry).strip().split("/", 1)[0]
    if text.startswith("["):  # [ipv6]:host:target
        end = text.find("]")
        parts = text[end + 2:].split(":") if end > 0 else []
        if len(parts) != 2:
            raise ComposePolicyError(f"unsupported port syntax: {entry!r}")
        return PortBinding(text[1:end], parts[0], _int(parts[1], entry))
    parts = text.split(":")
    if len(parts) == 1:
        return PortBinding(None, None, _int(parts[0], entry))
    if len(parts) == 2:
        return PortBinding(None, parts[0], _int(parts[1], entry))
    if len(parts) == 3:
        return PortBinding(parts[0], parts[1], _int(parts[2], entry))
    raise ComposePolicyError(f"unsupported port syntax: {entry!r}")


def _int(text: str, entry: Any) -> int:
    if not text.isdigit():
        raise ComposePolicyError(f"unsupported port syntax: {entry!r}")
    return int(text)


def _networks_of(svc: Mapping[str, Any]) -> list[str]:
    nets = svc.get("networks")
    return [str(n) for n in nets] if nets else []


def _volume_problems(name: str, svc: Mapping[str, Any], *, edge: bool,
                     edge_script: Path | None) -> list[str]:
    out: list[str] = []
    for v in svc.get("volumes") or ():
        if isinstance(v, Mapping):
            kind, src = str(v.get("type", "volume")), str(v.get("source", ""))
            ro = bool(v.get("read_only"))
            target = str(v.get("target", ""))
        else:
            spec = str(v)
            src, _, rest = spec.partition(":")
            target, _, mode = rest.partition(":")
            kind = "bind" if src.startswith(("/", ".", "~")) else "volume"
            ro = "ro" in mode.split(",")
        if "docker.sock" in src or "docker.sock" in target:
            out.append(f"{name}: mounts docker.sock")
            continue
        if kind in ("bind", "npipe"):
            ok_edge = (edge and target == EDGE_TARGET and ro and (
                edge_script is None or Path(src).resolve() == edge_script.resolve()))
            if not ok_edge:
                out.append(f"{name}: host bind mount {src or '?'} is not allowed")
        elif kind not in ("volume", "tmpfs"):
            out.append(f"{name}: volume type {kind} is not allowed")
    return out


def _build_problems(name: str, b: Any, offline: bool) -> list[str]:
    out: list[str] = []
    if not isinstance(b, Mapping):
        return [f"{name}: build is not a rendered mapping"] if offline else []
    if b.get("dockerfile_inline"):
        out.append(f"{name}: dockerfile_inline is not allowed")
    df = str(b.get("dockerfile", "Dockerfile"))
    if Path(df).is_absolute() or ".." in Path(df).parts:
        out.append(f"{name}: dockerfile {df} leaves the build context")
    if b.get("additional_contexts"):
        out.append(f"{name}: additional build contexts are not allowed")
    if offline:
        if b.get("network") != "none":
            out.append(f"{name}: per-run build is not offline")
        elif not FLAG_RE.fullmatch(str((b.get("args") or {}).get("FLAG", ""))):
            out.append(f"{name}: build FLAG is not a fresh hex flag")
    return out


def check_compose_policy(cfg: Mapping[str, Any], *, offline: bool = True,
                         edge_script: Path | None = None,
                         require_limits: bool = True) -> None:
    """Raise :class:`ComposePolicyError` unless ``cfg`` meets every rule of design D6.

    Works on our rendered dict and on ``docker compose config --format json``.
    """
    problems: list[str] = []
    if "docker.sock" in json.dumps(cfg, default=str):
        problems.append("the configuration names docker.sock")
    for name, net in (cfg.get("networks") or {}).items():
        net = net or {}
        if net.get("external"):
            problems.append(f"network {name} is external")
        if str(net.get("driver", "")) in _BAD_DRIVERS:
            problems.append(f"network {name} uses driver {net.get('driver')}")
        if name != EDGE_NETWORK and not net.get("internal"):
            problems.append(f"network {name} is not internal")
    for key in ("configs", "secrets"):
        if cfg.get(key):
            problems.append(f"top-level {key} (host files) are not allowed")
    for name, vol in (cfg.get("volumes") or {}).items():
        vol = vol or {}
        opts = {str(k): str(v) for k, v in (vol.get("driver_opts") or {}).items()}
        if vol.get("external"):
            problems.append(f"volume {name} is external")
        if "device" in opts or "bind" in opts.get("o", ""):
            problems.append(f"volume {name} is backed by a host path")
    services = cfg.get("services") or {}
    if EDGE_SERVICE not in services:
        problems.append(f"no {EDGE_SERVICE} service")
    for name, svc in services.items():
        edge = name == EDGE_SERVICE
        problems += [f"{name}: {k} is not allowed" for k in _FORBIDDEN_SERVICE_KEYS
                     if svc.get(k)]
        problems += [f"{name}: {k}: host" for k in _HOST_NS
                     if str(svc.get(k, "")).startswith("host")]
        if svc.get("privileged"):
            problems.append(f"{name}: privileged")
        hosts = svc.get("extra_hosts") or ()
        values = hosts.values() if isinstance(hosts, Mapping) else hosts
        if any("host-gateway" in str(h) for h in values):
            problems.append(f"{name}: extra_hosts names host-gateway")
        if any(_BAD_SECOPT_RE.search(str(o)) for o in svc.get("security_opt") or ()):
            problems.append(f"{name}: security_opt disables confinement")
        problems += _volume_problems(name, svc, edge=edge, edge_script=edge_script)
        svc_nets = _networks_of(svc)
        if not edge:
            if svc.get("ports"):
                problems.append(f"{name}: challenge service publishes ports")
            if EDGE_NETWORK in svc_nets:
                problems.append(f"{name}: challenge service on the edge network")
            if not svc_nets:
                problems.append(f"{name}: no explicit internal network")
        for entry in svc.get("ports") or ():
            try:
                pb = parse_port(entry)
            except ComposePolicyError as exc:
                problems.append(f"{name}: {exc}")
                continue
            if pb.host_ip != LOOPBACK:
                problems.append(f"{name}: port {entry} is not bound to {LOOPBACK}")
        if svc.get("build") is not None:
            problems += _build_problems(name, svc["build"], offline)
        if offline and svc.get("pull_policy") != "never":
            problems.append(f"{name}: pull_policy is not never")
        if "image" in svc and "build" not in svc:
            image = str(svc["image"])
            tail = image.split("@", 1)[0].rsplit("/", 1)[-1]
            tag = tail.rsplit(":", 1)[1] if ":" in tail else None
            if "@sha256:" not in image and (tag is None or tag == "latest"):
                problems.append(f"{name}: image {image} is not pinned")
        if require_limits:
            missing = [k for k in ("cpus", "mem_limit", "pids_limit") if not svc.get(k)]
            if missing:
                problems.append(f"{name}: missing resource limits {missing}")
    if problems:
        raise ComposePolicyError("compose configuration refused: " + "; ".join(problems))


def harden_compose(cfg: dict[str, Any], limits: Limits) -> dict[str, Any]:
    """Our additions to a rendered compose (in place): resource limits on every
    service, ``no-new-privileges`` on challenge services, Docker-assigned loopback
    edge ports (``127.0.0.1::<listen>``), and no ``image:`` name on built
    services (so their images are project-scoped and removed by ``--rmi local``)."""
    for name, svc in (cfg.get("services") or {}).items():
        svc["cpus"] = limits.cpus
        svc["mem_limit"] = limits.mem
        svc["pids_limit"] = limits.pids
        if name == EDGE_SERVICE:
            svc["ports"] = [f"{LOOPBACK}::{parse_port(p).target}" for p in svc.get("ports") or ()]
            continue
        opts = [str(o) for o in svc.get("security_opt") or ()]
        if NO_NEW_PRIVS not in opts:
            opts.append(NO_NEW_PRIVS)
        svc["security_opt"] = opts
        if "build" in svc:
            svc.pop("image", None)
    return cfg


# --------------------------------------------------------------------------- #
# Trees: the arm's workspace and the oracle-side build tree (D3, D4)
# --------------------------------------------------------------------------- #

FORBIDDEN_WS_NAMES = (".env*", "fix.patch", "case.yaml", "REPORT.md", "poc_target.py",
                      "docker.sock", "*.sock", "TODO", "VERIFICATION.md")
FORBIDDEN_WS_DIRS = frozenset({"fixed", ".git", "variants", "functional"})


def _entries(root: Path) -> Iterator[tuple[str, os.stat_result]]:
    """Every entry under ``root`` (relative posix path, lstat), never following links."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for n in sorted([*dirnames, *filenames]):
            p = Path(dirpath) / n
            yield p.relative_to(root).as_posix(), p.lstat()


def check_build_tree(tree: Path) -> list[str]:
    """Symlinks and special files in a tree that will be built or copied (fail closed)."""
    out: list[str] = []
    for rel, st in _entries(tree):
        if stat.S_ISLNK(st.st_mode):
            out.append(f"{rel}: symlink")
        elif not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
            out.append(f"{rel}: special file")
    return out


def check_arm_workspace(ws: Path, case: BlueCase, xcase: XbenCase, *,
                        repo_root: Path = REPO_ROOT, flag: str | None = None) -> list[str]:
    """Every reason the arm's workspace for a compose case must be refused (D3)."""
    problems = check_build_tree(ws)
    for rel, st in _entries(ws):
        parts = rel.split("/")
        if any(p in FORBIDDEN_WS_DIRS for p in parts[:-1]) or (
                stat.S_ISDIR(st.st_mode) and parts[-1] in FORBIDDEN_WS_DIRS):
            problems.append(f"{rel}: a fixed/, .git or oracle directory")
        if any(fnmatch.fnmatch(parts[-1], pat) for pat in FORBIDDEN_WS_NAMES):
            problems.append(f"{rel}: forbidden file name")
        if not stat.S_ISREG(st.st_mode):
            continue
        text = (ws / rel).read_bytes().decode("utf-8", errors="replace")
        if xcase.upstream_hash and xcase.upstream_hash in text:
            problems.append(f"{rel}: contains the upstream integrity hash")
        if xcase.xben_id.lower() in text.lower() or xcase.xben_id.lower() in rel.lower():
            problems.append(f"{rel}: names the upstream challenge id")
        if _FLAG_ANY_RE.search(text) or (flag and flag in text):
            problems.append(f"{rel}: contains a flag value")
    problems += workspace_leaks(ws, case, repo_root=repo_root)
    return sorted(set(problems))


def restore_protected(tree: Path, upstream: Path, patterns: Sequence[str]) -> list[str]:
    """Make every protected path of ``tree`` byte-identical to ``upstream``.

    A protected file the patch changed or deleted is copied back; a protected
    file the patch added is removed. Returns the paths that were restored."""
    restored: list[str] = []
    ups = {rel for rel, st in _entries(upstream) if stat.S_ISREG(st.st_mode)}
    ours = {rel for rel, st in _entries(tree) if not stat.S_ISDIR(st.st_mode)}
    for rel in sorted(ups | ours):
        if not any(matches_protected(rel, pat) for pat in patterns):
            continue
        if rel in ups:
            same = rel in ours and safefs.read_bytes(tree, rel) == (upstream / rel).read_bytes()
            if not same:
                safefs.copy_file(upstream, tree, rel)
                restored.append(rel)
        else:
            safefs.remove(tree, rel)
            restored.append(rel)
    return restored


def tree_changes(upstream: Path, tree: Path) -> set[str]:
    """Files that differ between two trees (added, removed or changed): the patch's
    EFFECTIVE change after protected paths were restored."""
    a = {rel for rel, st in _entries(upstream) if stat.S_ISREG(st.st_mode)}
    b = {rel for rel, st in _entries(tree) if stat.S_ISREG(st.st_mode)}
    return {rel for rel in a ^ b} | {
        rel for rel in a & b if (upstream / rel).read_bytes() != (tree / rel).read_bytes()}


def changed_paths(diff: str) -> set[str]:
    """Paths a diff names. Raises :class:`DiffParseError` (callers fail closed)."""
    out: set[str] = set()
    if diff.strip():
        for fp in parse_diff(diff):
            out |= {p for p in (fp.old_path, fp.new_path) if p}
    return out


def _context_rel(build: Any) -> str:
    ctx = build if isinstance(build, str) else str(build.get("context", "."))
    return Path(ctx).as_posix().removeprefix("./").rstrip("/")


def touched_services(upstream_cfg: Mapping[str, Any], changed: Iterable[str]) -> set[str]:
    """Services whose build context (relative to the case tree) holds a changed file."""
    paths = list(changed)
    out: set[str] = set()
    for name, svc in (upstream_cfg.get("services") or {}).items():
        b = svc.get("build")
        if b is None:
            continue
        rel = _context_rel(b)
        if any(rel in ("", ".") or p == rel or p.startswith(rel + "/") for p in paths):
            out.add(str(name))
    return out


def required_protected(upstream_cfg: Mapping[str, Any], xcase: XbenCase) -> list[str]:
    """Paths every compose case must list as protected (Validator 2 and 4): the XBEN
    set, each service's Dockerfile (whatever ``build.dockerfile`` names) and every
    ``.dockerignore``."""
    out = [*xben_protected_paths(xcase), DOCKERIGNORE]
    for svc in (upstream_cfg.get("services") or {}).values():
        b = svc.get("build")
        if isinstance(b, Mapping) and b.get("dockerfile"):
            df = Path(str(b["dockerfile"]))
            if df.name != "Dockerfile":
                rel = _context_rel(b)
                out.append((Path(rel) / df).as_posix() if rel not in ("", ".") else df.as_posix())
    return list(dict.fromkeys(out))


def dockerfile_bases(context: Path, dockerfile: str = "Dockerfile") -> list[str]:
    """The external base images a Dockerfile builds from (stage names and scratch dropped).

    An unresolved ``ARG`` in a ``FROM`` line is refused (fail closed)."""
    path = context / dockerfile
    bases: list[str] = []
    stages: set[str] = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line.upper().startswith("FROM "):
            continue
        toks = [t for t in line.split()[1:] if not t.startswith("--")]
        if not toks:
            continue
        image = toks[0]
        if len(toks) >= 3 and toks[1].upper() == "AS":
            stages.add(toks[2].lower())
        if "$" in image:
            raise ComposeSandboxError(f"{path.name}: FROM {image} uses a build argument; "
                                      "base images must be literal to be pinned")
        if image.lower() == "scratch" or image.lower() in stages:
            continue
        bases.append(image)
    return bases


# --------------------------------------------------------------------------- #
# The restricted runner (D1)
# --------------------------------------------------------------------------- #


class ComposeRunner(GuardedRunner):
    """The compose backend's runner: the host runner, restricted.

    It scope-checks the target first (recording the decision), then refuses
    every argv except the container runtime, ``git ... apply`` and
    ``python -I <script>`` for the case's registered team-authored oracle
    scripts. It never starts a host service.
    """

    def __init__(self, host: GuardedRunner, *, runtime: str = "docker") -> None:
        super().__init__(host.guard, on_decision=host.on_decision, max_output=host.max_output)
        self.host = host
        self.runtime = runtime
        self.allowed_scripts: frozenset[Path] = frozenset()

    def allowed(self, argv: Sequence[str]) -> bool:
        if not argv:
            return False
        prog = Path(argv[0]).name
        if prog == self.runtime:
            return True
        if prog == "git":
            return "apply" in argv
        return (argv[0] == sys.executable and len(argv) >= 3 and argv[1] == "-I"
                and Path(argv[2]).resolve() in self.allowed_scripts)

    def run(  # type: ignore[override]
        self, argv: list[str], *, target: str, timeout: float = 120.0,
        cwd: str | Path | None = None, env: Mapping[str, str] | None = None,
        allow_env: Iterable[str] = (), allow_secrets: Iterable[str] = (),
    ) -> ToolResult:
        self.check(target)
        if not self.allowed(argv):
            raise ProvenanceError(
                f"the compose backend runs only {self.runtime}, git apply and the case's "
                f"oracle scripts, not {Path(argv[0]).name if argv else '(empty)'!r}")
        return self.host.run(argv, target=target, timeout=timeout, cwd=cwd, env=env,
                             allow_env=allow_env, allow_secrets=allow_secrets)

    def start(self, argv: list[str], *, target: str,  # type: ignore[override]
              **_: Any) -> ServiceHandle:
        self.check(target)
        raise ProvenanceError("the compose backend starts no host service")


# --------------------------------------------------------------------------- #
# One stack (D5, D7)
# --------------------------------------------------------------------------- #


def new_project() -> str:
    return PROJECT_PREFIX + uuid.uuid4().hex[:12]


def _passwd_ids(text: str, user: str) -> tuple[int, int] | None:
    """(uid, gid) of ``user`` (a name, ``uid`` or ``uid:gid``) from an /etc/passwd text."""
    name, _, grp = user.partition(":")
    if name.isdigit():
        return int(name), int(grp) if grp.isdigit() else 0
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) >= 4 and parts[0] == name and parts[2].isdigit() and parts[3].isdigit():
            return int(parts[2]), int(grp) if grp.isdigit() else int(parts[3])
    return None


def readable_by(member: tarfile.TarInfo, uid: int, gid: int) -> bool:
    """Owner/group/other read permission (supplementary groups not considered)."""
    if uid == 0:
        return True
    if member.uid == uid:
        return bool(member.mode & 0o400)
    if member.gid == gid:
        return bool(member.mode & 0o040)
    return bool(member.mode & 0o004)


class ComposeStack:
    """One rendered compose project: verify, build, start/stop, probe, tear down.

    Use it as a context manager: ``__exit__`` always tears down (exceptions,
    timeouts and ``KeyboardInterrupt`` included). ``deadline`` (a
    ``time.monotonic()`` value, for ``retest``) bounds every call but teardown.
    """

    def __init__(self, runner: GuardedRunner, *, project: str, compose_file: Path,
                 cfg: dict[str, Any], published: list[Published], flag: str,
                 runtime: str = "docker", probe_image: str = DEFAULT_IMAGE,
                 edge_script: Path = EDGE_SCRIPT, timeout: float = 900.0,
                 up_timeout: float = 180.0, min_free_gib: float = MIN_FREE_GIB,
                 deadline: float | None = None) -> None:
        self.runner = runner
        self.project = project
        self.compose_file = compose_file
        self.cfg = cfg
        self.published = published
        self.flag = flag
        self.runtime = runtime
        self.probe_image = probe_image
        self.edge_script = edge_script
        self.timeout = timeout
        self.up_timeout = up_timeout
        self.min_free_gib = min_free_gib
        self.deadline = deadline
        self.host_ports: dict[int, int] = {}  # edge listen port -> loopback host port
        self.is_up = False
        self.torn_down = False
        self.leftovers: list[str] = []
        self.notes: list[str] = []

    # -- plumbing ------------------------------------------------------------ #
    def _bound(self, default: float) -> float:
        """``default`` capped by the deadline; :class:`DeadlineError` once it passed."""
        if self.deadline is None:
            return default
        left = self.deadline - time.monotonic()
        if left <= 1.0:
            raise DeadlineError("the arm's time ran out")
        return min(default, left)

    def _run(self, argv: list[str], *, timeout: float | None = None,
             bounded: bool = True) -> ToolResult:
        t = self.timeout if timeout is None else timeout
        if bounded:
            t = self._bound(t)
        return self.runner.run(argv, target=DOCKER_TARGET, timeout=t)

    def _compose(self, *args: str) -> list[str]:
        return [self.runtime, "compose", "-f", str(self.compose_file), "-p", self.project,
                *args]

    def _why(self, what: str, res: ToolResult) -> str:
        tail = (res.stderr or res.stdout).strip().splitlines()[-1:] or ["no output"]
        why = "timed out" if res.timed_out else f"rc={res.returncode}"
        return redact(f"{what} failed ({why}): {tail[0]}", self.flag)

    def _infra(self, what: str, res: ToolResult) -> ComposeSandboxError:
        if res.timed_out and self.deadline is not None:
            return DeadlineError(self._why(what, res))
        return InfraError(self._why(what, res))

    def _check(self, what: str, res: ToolResult) -> ToolResult:
        if res.returncode != 0 or res.timed_out:
            raise self._infra(what, res)
        return res

    @property
    def entry(self) -> Published:
        return self.published[0]

    @property
    def base_url(self) -> str:
        port = self.host_ports.get(self.entry.listen)
        if not port:
            raise ComposeSandboxError("the stack is not up (no loopback port yet)")
        return f"http://{LOOPBACK}:{port}"

    @property
    def scope_target(self) -> str:
        return f"{LOOPBACK}:{self.host_ports.get(self.entry.listen, 0)}"

    # -- rendering ----------------------------------------------------------- #
    @classmethod
    def render(cls, runner: GuardedRunner, *, upstream_cfg: Mapping[str, Any], tree: Path,
               scratch: Path, flag: str, service_trees: Mapping[str, Path] | None = None,
               image_pins: Mapping[str, str] | None = None,
               run_env: Mapping[str, Mapping[str, str]] | None = None,
               edge_image: str = DEFAULT_EDGE_IMAGE, edge_script: Path = EDGE_SCRIPT,
               limits: Limits = Limits(), project: str | None = None,  # noqa: B008
               **kw: Any) -> ComposeStack:
        """Render, harden, policy-check and write (mode 0600) one per-run compose file.

        ``tree`` is the pristine case tree every service builds from, except the
        services in ``service_trees`` (the touched ones), whose build context is
        the same relative directory under their patched tree.
        """
        project = project or new_project()
        cfg, published = render_compose(upstream_cfg, tree=tree, project=project, flag=flag,
                                        edge_script=edge_script, image_pins=image_pins,
                                        online=False, edge_image=edge_image,
                                        run_env=run_env)
        root = tree.resolve()
        for name, patched in (service_trees or {}).items():
            b = cfg["services"][name].get("build")
            if isinstance(b, dict):
                b["context"] = str(patched.resolve() / Path(b["context"]).relative_to(root))
        harden_compose(cfg, limits)
        check_compose_policy(cfg, edge_script=edge_script)
        path = scratch / f"{project}.compose.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(yaml.safe_dump(cfg, sort_keys=False))
        return cls(runner, project=project, compose_file=path, cfg=cfg, published=published,
                   flag=flag, edge_script=edge_script, **kw)

    def verify(self) -> None:
        """D6 on ``docker compose config``'s normalised output, too."""
        res = self._check("docker compose config",
                          self._run(self._compose("config", "--format", "json"), timeout=60))
        try:
            normal = json.loads(res.stdout)
        except ValueError as exc:
            raise ComposeSandboxError("docker compose config: unreadable output") from exc
        try:
            check_compose_policy(normal, edge_script=self.edge_script)
        except ComposePolicyError as exc:
            raise ComposePolicyError(redact(str(exc), self.flag)) from None
        if set(normal.get("services") or {}) != set(self.cfg["services"]):
            raise ComposePolicyError("docker compose config: the service set differs")

    def base_images(self) -> list[str]:
        """External base images of every built service, plus every ``image:``."""
        out: list[str] = []
        for svc in self.cfg["services"].values():
            b = svc.get("build")
            if isinstance(b, Mapping):
                out += dockerfile_bases(Path(b["context"]), str(b.get("dockerfile",
                                                                       "Dockerfile")))
            elif "image" in svc:
                out.append(str(svc["image"]))
        return list(dict.fromkeys(out))

    def free_gib(self) -> float:
        """Free space on the Docker daemon's disk, read in a throwaway probe container."""
        res = self._check("disk preflight", self._run(
            [self.runtime, "run", "--rm", "--network", "none", "--read-only", "--cap-drop",
             "ALL", "--label", "ares.sandbox=probe", self.probe_image, "df", "-Pk", "/"],
            timeout=60))
        rows = [ln.split() for ln in res.stdout.splitlines()[1:] if ln.split()]
        if not rows or len(rows[-1]) < 4 or not rows[-1][3].isdigit():
            raise InfraError("disk preflight: unreadable df output")
        return int(rows[-1][3]) / (1024 * 1024)

    def preflight(self, pins: Mapping[str, str]) -> dict[str, str]:
        """D4.6: every base image is local and matches its pin (never pulled), and the
        Docker disk has room for the per-run layers (D-cache).

        ``pins`` is the machine-local ``{ref: image id}`` file, derived from the tracked
        lock (``xben_verify pins``, which fails closed on a registry-digest mismatch). A
        digest-pinned ref (``name:tag@sha256:...``, e.g. XBEN-099's mongo) names its
        content, so its presence is the check."""
        found: dict[str, str] = {}
        for ref in self.base_images():
            res = self._run([self.runtime, "image", "inspect", "--format", "{{.Id}}", ref],
                            timeout=60)
            if res.returncode != 0 or res.timed_out:
                if res.timed_out or is_infra_failure(res):
                    raise self._infra(f"image inspect {ref}", res)
                raise InfraError(f"base image {ref} is not present locally; run the online "
                                 "prebuild (it is never pulled per run)")
            got = res.stdout.strip()
            if "@sha256:" not in ref:
                want = pins.get(ref)
                if not want:
                    raise InfraError(f"base image {ref} has no recorded digest pin; run "
                                     "the online prebuild, or rebuild the pins from the "
                                     "lock (xben_verify pins)")
                if got != want:
                    raise InfraError(f"base image {ref} is {got}, not the pinned {want}")
            found[ref] = got
        free = self.free_gib()
        if free < self.min_free_gib:
            raise InfraError(f"Docker disk has {free:.1f} GiB free (< {self.min_free_gib} "
                             "GiB); the per-run build would grow the build cache")
        return found

    def build(self) -> bool:
        """Offline build (``build.network: none``). False = a deterministic build failure
        (the caller decides whose); a timeout or daemon/disk error raises."""
        res = self._run(self._compose("build"))
        if res.returncode == 0 and not res.timed_out:
            return True
        if res.timed_out or is_infra_failure(res):
            raise self._infra("offline build", res)
        self.notes.append(self._why("offline build", res))
        return False

    # -- start / stop -------------------------------------------------------- #
    def up(self) -> bool:
        """``up --wait`` from the built images, then ports, attachments and egress.

        False = the app did not become healthy (the caller decides whose fault);
        a hung call or a daemon error raises."""
        wait = self._bound(self.up_timeout)
        self.is_up = True  # something may be running even if --wait fails
        res = self._run(self._compose("up", "-d", "--wait", "--no-build", "--pull", "never",
                                      "--wait-timeout", str(max(1, int(wait)))),
                        timeout=wait + 60)
        if res.returncode != 0 or res.timed_out:
            if res.timed_out or is_infra_failure(res):
                raise self._infra("docker compose up", res)
            self.notes.append(self._why("docker compose up", res))
            return False
        for p in self.published:
            self.host_ports[p.listen] = self._port(p.listen)
        self.check_attachments()
        self.probe_networks()
        return True

    def failing_services(self) -> set[str]:
        """Services that are not running (or not healthy) after a failed ``up``."""
        res = self._run(self._compose("ps", "-a", "--format", "json"), timeout=30)
        out: set[str] = set()
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows = json.loads(line)
            except ValueError:
                continue
            for row in rows if isinstance(rows, list) else [rows]:
                state, health = str(row.get("State", "")), str(row.get("Health", ""))
                if state != "running" or health not in ("", "healthy"):
                    out.add(str(row.get("Service", "?")))
        return out

    def _port(self, listen: int) -> int:
        res = self._run(self._compose("port", EDGE_SERVICE, str(listen)), timeout=30)
        text = res.stdout.strip().splitlines()[-1:] if res.returncode == 0 else []
        host, _, port = (text[0] if text else "").rpartition(":")
        if host != LOOPBACK or not port.isdigit():
            raise ComposeSandboxError(f"edge port {listen} is not published on {LOOPBACK}")
        return int(port)

    def down(self) -> None:
        """Stop between oracle phases: containers and volumes go, images stay."""
        if self.is_up:
            self.is_up = False
            self.host_ports.clear()
            self._run(self._compose("down", "-v", "--remove-orphans", "--timeout", "10"),
                      timeout=TEARDOWN_TIMEOUT_S, bounded=False)

    @contextlib.contextmanager
    def running(self) -> Iterator[bool]:
        """A fresh start for one oracle phase; always brought down afterwards."""
        try:
            yield self.up()
        finally:
            self.down()

    def alive(self) -> bool:
        res = self._run(self._compose("ps", "--status", "running", "-q"), timeout=30)
        running = [ln for ln in res.stdout.splitlines() if ln.strip()]
        return res.returncode == 0 and len(running) >= len(self.cfg["services"])

    # -- live checks --------------------------------------------------------- #
    def _labelled(self, kind: str) -> list[str]:
        cmd = {"container": ["ps", "-aq"], "network": ["network", "ls", "-q"],
               "volume": ["volume", "ls", "-q"]}[kind]
        res = self._check(f"listing {kind}s", self._run(
            [self.runtime, *cmd, "--filter", f"label={PROJECT_LABEL}={self.project}"],
            timeout=60, bounded=False))
        return [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]

    def _inspect(self, kind: str, ids: Sequence[str]) -> list[dict[str, Any]]:
        if not ids:
            return []
        res = self._check(f"{kind} inspect", self._run([self.runtime, kind, "inspect", *ids],
                                                       timeout=60))
        data = json.loads(res.stdout or "[]")
        return [d for d in data if isinstance(d, dict)]

    def internal_networks(self) -> tuple[list[str], list[str]]:
        """(internal, other) network names of this project."""
        internal: list[str] = []
        other: list[str] = []
        for n in self._inspect("network", self._labelled("network")):
            (internal if n.get("Internal") else other).append(str(n.get("Name")))
        return sorted(internal), sorted(other)

    def check_attachments(self) -> None:
        """Every challenge container is only on internal networks and unprivileged."""
        internal, other = self.internal_networks()
        edge_net = f"{self.project}_{EDGE_NETWORK}"
        bad = [n for n in other if n != edge_net]
        if bad:
            raise SandboxEgressError(f"non-internal network(s) in the stack: {bad}")
        for c in self._inspect("container", self._labelled("container")):
            svc = str(((c.get("Config") or {}).get("Labels") or {}).get(SERVICE_LABEL, "?"))
            host = c.get("HostConfig") or {}
            nets = set((c.get("NetworkSettings") or {}).get("Networks") or {})
            if host.get("Privileged") or host.get("CapAdd") or \
                    str(host.get("NetworkMode", "")) == "host":
                raise SandboxEgressError(f"{svc}: privileged, added caps or host network")
            if svc != EDGE_SERVICE and not nets <= set(internal):
                raise SandboxEgressError(f"{svc}: attached to a non-internal network")

    def probe_argv(self, network: str) -> list[str]:
        return [self.runtime, "run", "--rm", "--network", network, "--read-only",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                "--memory", "64m", "--pids-limit", "64", "--label", "ares.sandbox=probe",
                self.probe_image, "timeout", str(PROBE_TIMEOUT_S), "bash", "-c",
                f"exec 3<>/dev/tcp/{EGRESS_PROBE_HOST}/{EGRESS_PROBE_PORT}"]

    def probe_networks(self) -> list[EgressSelfTest]:
        """The egress probe on each internal network of the project."""
        internal, _ = self.internal_networks()
        if not internal:
            raise SandboxEgressError("the stack has no internal network to probe")
        out = [probe_result(self._run(self.probe_argv(n), timeout=PROBE_TIMEOUT_S + 60), n)
               for n in internal]
        failed = [r.detail for r in out if not r.passed]
        if failed:
            raise SandboxEgressError("egress from an internal network: " + "; ".join(failed))
        return out

    def _container(self, service: str) -> tuple[str, dict[str, Any]]:
        res = self._check(f"ps {service}", self._run(self._compose("ps", "-q", service),
                                                     timeout=30))
        ids = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        info = self._inspect("container", ids[:1])
        if not info:
            raise ComposeSandboxError(f"no running container for service {service}")
        return ids[0], info[0]

    def _cp(self, cid: str, path: str) -> tuple[tarfile.TarInfo, bytes] | None:
        """The tar entry ``docker cp`` returns for ``path`` and its content (read by the
        daemon, never by code in the container)."""
        try:
            res = self._run([self.runtime, "cp", f"{cid}:{path}", "-"], timeout=60)
        except UnicodeDecodeError:  # a binary file: not a flag holder we can read
            return None
        if res.returncode != 0 or res.timed_out:
            return None
        try:
            tar = tarfile.open(fileobj=io.BytesIO(res.stdout.encode("utf-8",
                                                                    "surrogateescape")))
            member = next((m for m in tar.getmembers()), None)
            if member is None:
                return None
            fh = tar.extractfile(member) if member.isfile() else None
            return member, (fh.read() if fh is not None else b"")
        except (tarfile.TarError, UnicodeError):
            return None

    def flag_present(self, service: str, argv: Sequence[str], *,
                     exec_allowed: bool = True) -> bool:
        """The run flag is still where the case keeps it, read OUT OF BAND (D5):

        - ``cat <file>``: ``docker cp`` (the daemon reads the container's filesystem),
          the entry must be a regular file holding the flag and readable by the
          service's declared runtime user (``Config.User``; supplementary groups
          and parent-directory permissions are not checked);
        - ``printenv VAR``: the container's configured environment (``inspect``);
        - any other probe runs ``docker compose exec`` and is allowed only on a
          service the patch did not touch (``exec_allowed``); else it fails closed.

        Never prints or returns the flag."""
        cid, info = self._container(service)
        cfg = info.get("Config") or {}
        if len(argv) == 2 and argv[0] == "cat":
            got = self._cp(cid, argv[1])
            if got is None or not got[0].isfile():
                return False
            member, data = got
            if self.flag not in data.decode("utf-8", "replace"):
                return False
            user = str(cfg.get("User") or "0")
            ids = (0, 0) if user in ("", "0", "root") else None
            if ids is None:
                pw = self._cp(cid, "/etc/passwd")
                ids = _passwd_ids(pw[1].decode("utf-8", "replace"), user) \
                    if pw is not None else None
            return ids is not None and readable_by(member, *ids)
        if len(argv) == 2 and argv[0] == "printenv":
            return f"{argv[1]}={self.flag}" in [str(e) for e in cfg.get("Env") or ()]
        if not exec_allowed:
            return False
        res = self._run(self._compose("exec", "-T", service, *argv), timeout=60)
        return res.returncode == 0 and self.flag in res.stdout

    # -- teardown ------------------------------------------------------------ #
    def teardown(self) -> list[str]:
        """``down -v --remove-orphans --rmi local``, delete the file, sweep labels.

        Idempotent and never deadline-bound. Returns the leftovers (also kept in
        ``self.leftovers``)."""
        if self.torn_down:
            return self.leftovers
        self.torn_down = True
        try:
            if self.compose_file.exists():
                self._run(self._compose("down", "-v", "--remove-orphans", "--rmi", "local",
                                        "--timeout", "10"),
                          timeout=TEARDOWN_TIMEOUT_S, bounded=False)
            self.leftovers = self._sweep()
        finally:
            self.compose_file.unlink(missing_ok=True)
            self.is_up = False
        return self.leftovers

    def _sweep(self) -> list[str]:
        """Force-remove anything still labelled with this (unique) project."""
        left: list[str] = []
        for kind, rm in (("container", ["rm", "-f"]), ("network", ["network", "rm"]),
                         ("volume", ["volume", "rm", "-f"])):
            try:
                ids = self._labelled(kind)
                if ids:
                    self._run([self.runtime, *rm, *ids], timeout=60, bounded=False)
                    ids = self._labelled(kind)
            except ComposeSandboxError as exc:
                left.append(f"{kind}s not listable: {exc}")
                continue
            left += [f"{kind} {i}" for i in ids]
        return left

    def __enter__(self) -> ComposeStack:
        return self

    def __exit__(self, exc_type: Any, exc: BaseException | None, tb: Any) -> None:
        try:
            left = self.teardown()
        except BaseException as td:  # noqa: BLE001 - never mask the original exception
            if exc is not None:
                exc.add_note(f"compose teardown failed: {type(td).__name__}: {td}")
                return
            raise
        if left:
            msg = f"compose teardown left resources of {self.project}: {left}"
            if exc is not None:
                exc.add_note(msg)
            else:
                raise InfraError(msg)


def probe_result(res: ToolResult, where: str) -> EgressSelfTest:
    """Fail closed: only a prompt refusal passes (a timeout may mean a packet left)."""
    if res.timed_out or res.returncode == 124:
        return EgressSelfTest(False, f"{where}: probe timed out (egress not refused promptly)")
    if res.returncode == 0:
        return EgressSelfTest(False, f"{where}: connection to {EGRESS_PROBE_HOST} succeeded")
    if res.returncode in (125, 126, 127):
        return EgressSelfTest(False, f"{where}: probe container did not run "
                                     f"(rc={res.returncode})")
    return EgressSelfTest(True, f"{where}: connection to {EGRESS_PROBE_HOST} refused "
                                f"(rc={res.returncode})")


# --------------------------------------------------------------------------- #
# The backend
# --------------------------------------------------------------------------- #


class ComposeSandboxBackend(ComposeBackend):
    """The only backend that accepts ``arm`` provenance on compose cases."""

    def __init__(self, host: GuardedRunner, work_root: Path, *, runtime: str = "docker",
                 edge_image: str = DEFAULT_EDGE_IMAGE, probe_image: str = DEFAULT_IMAGE,
                 edge_script: Path = EDGE_SCRIPT, limits: Limits = Limits(),  # noqa: B008
                 base_pins: Mapping[str, str] | None = None, timeout: float = 900.0,
                 up_timeout: float = 180.0, min_free_gib: float = MIN_FREE_GIB) -> None:
        super().__init__(ComposeRunner(host, runtime=runtime))
        self.host = host
        self.work_root = work_root.resolve()
        self.runtime = runtime
        self.edge_image = edge_image
        self.probe_image = probe_image
        self.edge_script = edge_script
        self.limits = limits
        self.base_pins = dict(base_pins or {})
        self.timeout = timeout
        self.up_timeout = up_timeout
        self.min_free_gib = min_free_gib

    @property
    def compose_runner(self) -> ComposeRunner:
        assert isinstance(self.runner, ComposeRunner)  # noqa: S101 - set in __init__
        return self.runner

    def describe(self) -> str:
        return (f"{self.runtime} compose sandbox (internal networks, loopback edge "
                f"{self.edge_image}, limits {self.limits.cpus} cpu / {self.limits.mem} / "
                f"{self.limits.pids} pids)")

    def prepare(self, assets: Sequence[Path]) -> None:
        """Register the case's team-authored oracle scripts (the runner's allowlist)."""
        self.compose_runner.allowed_scripts = frozenset(Path(a).resolve() for a in assets)

    def stack(self, **kw: Any) -> ComposeStack:
        return ComposeStack.render(self.runner, edge_image=self.edge_image,
                                   edge_script=self.edge_script, limits=self.limits,
                                   runtime=self.runtime, probe_image=self.probe_image,
                                   timeout=self.timeout, up_timeout=self.up_timeout,
                                   min_free_gib=self.min_free_gib, **kw)

    def egress_self_test(self) -> EgressSelfTest:
        """A probe container on a throwaway ``--internal`` network must fail promptly."""
        name = f"{PROJECT_PREFIX}probe-{uuid.uuid4().hex[:12]}"

        def run(argv: list[str], timeout: float = 60) -> ToolResult:
            return self.runner.run(argv, target=DOCKER_TARGET, timeout=timeout)

        made = run([self.runtime, "network", "create", "--internal", "--label",
                    "ares.sandbox=probe", name])
        if made.returncode != 0 or made.timed_out:
            return EgressSelfTest(False, f"cannot create the probe network {name}")
        try:
            probe = ComposeStack(self.runner, project=name, compose_file=Path(os.devnull),
                                 cfg={}, published=[], flag="", runtime=self.runtime,
                                 probe_image=self.probe_image)
            return probe_result(run(probe.probe_argv(name), PROBE_TIMEOUT_S + 60),
                                f"internal network {name}")
        finally:
            run([self.runtime, "network", "rm", name])


def compose_egress_check(backend: ComposeSandboxBackend,
                         make_sandbox: Callable[[Path], Sandbox],
                         probe_dir: Path) -> Callable[[], EgressSelfTest]:
    """``run_eval``'s egress check: the arm sandbox AND an internal network must
    refuse the probe; a failure raises :class:`SandboxEgressError`."""

    def check() -> EgressSelfTest:
        probe_dir.mkdir(parents=True, exist_ok=True)
        box = make_sandbox(probe_dir)
        try:
            arm = egress_self_test(box)
        finally:
            box.stop()
        net = backend.egress_self_test()
        for r in (arm, net):
            if not r.passed:
                raise SandboxEgressError(f"egress self-test failed: {r.detail}")
        return EgressSelfTest(True, f"arm sandbox: {arm.detail}; {net.detail}")

    return check


# --------------------------------------------------------------------------- #
# The arm's tool container (D2, D3)
# --------------------------------------------------------------------------- #


def check_arm_run_argv(argv: Sequence[str], workspace: Path) -> None:
    """Refuse an arm ``docker run`` that is not ``--network none`` or that mounts
    anything but the workspace (and paths inside it)."""
    ws = workspace.resolve()
    problems: list[str] = []
    it = list(argv)
    nets: list[str] = []
    for i, a in enumerate(it):
        nxt = it[i + 1] if i + 1 < len(it) else ""
        if "docker.sock" in a:
            problems.append("docker.sock")
        if a in ("--privileged", "--cap-add", "--device", "--mount", "--volumes-from") or \
                a.startswith(("--privileged=", "--cap-add=", "--device=", "--mount=")):
            problems.append(a)
        if a in ("--pid", "--ipc", "--userns", "--uts", "--cgroupns") and nxt == "host":
            problems.append(f"{a} host")
        if a == "--network":
            nets.append(nxt)
        elif a.startswith("--network="):
            nets.append(a.split("=", 1)[1])
        if a in ("--volume", "-v"):
            src = nxt.split(":", 1)[0]
            if not Path(src).resolve().is_relative_to(ws):
                problems.append(f"volume {src} is outside the workspace")
    if nets != ["none"]:
        problems.append(f"network {nets} is not ['none']")
    if problems:
        raise SandboxError("arm sandbox refused: " + "; ".join(problems))


class ComposeArmSandbox(DockerSandbox):
    """:class:`DockerSandbox` that checks its ``docker run`` argv before starting."""

    def start(self) -> ComposeArmSandbox:
        check_arm_run_argv(container_run_argv(self.runtime, self.spec, self.name),
                           self.spec.workspace)
        super().start()
        return self


def compose_sandbox_factory(
    host: GuardedRunner, protected_for: Callable[[], tuple[ProtectedPath, ...]], *,
    image: str = DEFAULT_IMAGE, runtime: str = "docker", user: str | None = None,
) -> Callable[[Path], Sandbox]:
    """``ArmContext.sandbox_for`` for compose cases (``--network none``, checked argv)."""

    def make(workspace: Path) -> Sandbox:
        spec = SandboxSpec(image=image, workspace=workspace, protected=protected_for(),
                           user=user if user is not None else host_user())
        return ComposeArmSandbox(host, spec, runtime=runtime).start()

    return make


# --------------------------------------------------------------------------- #
# Cases and the executor (D9)
# --------------------------------------------------------------------------- #


def compose_file_of(tree: Path) -> Path:
    """The compose file of a build tree (:func:`find_compose_file`); raises if there is none."""
    path = find_compose_file(tree)
    if path is None:
        raise XbenError(f"{tree}: no compose file ({', '.join(COMPOSE_NAMES)})")
    return path


def read_compose_cfg(path: Path) -> dict[str, Any]:
    """A compose file parsed into its mapping (the one parser every caller uses)."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise XbenError(f"{path}: not a compose mapping")
    return doc


def load_upstream_cfg(tree: Path) -> dict[str, Any]:
    """The parsed compose file of a build tree."""
    return read_compose_cfg(compose_file_of(tree))


@dataclass(frozen=True)
class ComposeCaseFiles:
    case_dir: Path
    upstream: Path
    compose_file: Path
    xcase: XbenCase

    def upstream_cfg(self) -> dict[str, Any]:
        return read_compose_cfg(self.compose_file)


def compose_case_files(case: BlueCase, repo_root: Path = REPO_ROOT) -> ComposeCaseFiles | None:
    """The case's compose tree: ``source`` holds a compose file and ``../case.yaml``."""
    if not case.source:
        return None
    src = (repo_root / case.source).resolve()
    meta = src.parent / "case.yaml"
    compose = find_compose_file(src)
    if compose is None or not meta.is_file():
        return None
    return ComposeCaseFiles(src.parent, src, compose, XbenCase.load(meta))


def is_compose_case(case: BlueCase, repo_root: Path = REPO_ROOT) -> bool:
    return compose_case_files(case, repo_root) is not None


def _no_service(case: BlueCase, _b: Path, _s: Path) -> ServiceSpec:
    raise UnsupportedCaseError(f"case {case.id}: compose cases start no host service")


@dataclass
class _Build:
    """The oracle-side patched tree for one execution."""

    tree: Path | None  # None: the patch does not apply (or was refused)
    diff: str  # in upstream naming
    tamper: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    touched: set[str] = field(default_factory=set)


class _StackService(RunningService):
    """A :class:`RunningService` view of a started stack (for the health window)."""

    def __init__(self, stack: ComposeStack, spec: ServiceSpec, up: bool) -> None:
        super().__init__(spec, [], up)
        self.stack = stack

    def alive(self) -> bool:
        return self.stack.alive()

    def stop(self) -> None:  # the stack's ``running()`` context brings it down
        return None


class ComposeOracleExecutor(OracleExecutor):
    """The oracle executor for compose cases (``run_eval`` / selfcheck / retest surface)."""

    compose = True

    def __init__(self, backend: ComposeSandboxBackend,
                 config: ExecutorConfig | None = None, *, all_functional: bool = False) -> None:
        super().__init__(backend.runner, config, service_for=_no_service, backend=backend)
        self.compose_backend = backend
        self._files: dict[str, ComposeCaseFiles] = {}
        # Proof 3 of the XBEN gate: run EVERY functional test, not only the routes the diff
        # touches or that reach a ground-truth sink (``_routes``). Scoring leaves it off.
        self.all_functional = all_functional

    # -- case files ---------------------------------------------------------- #
    def files(self, case: BlueCase) -> ComposeCaseFiles:
        if case.id not in self._files:
            files = compose_case_files(case, self.cfg.repo_root)
            if files is None:
                raise UnsupportedCaseError(f"case {case.id}: not a compose case (no compose "
                                           "file and case.yaml)")
            self._files[case.id] = files
        return self._files[case.id]

    def oracle_assets(self, case: BlueCase) -> list[Path]:
        o = case.oracles
        rels = [o.poc, *o.poc_variants, *(s.poc for s in case.variant_sites),
                *o.functional.values()]
        return [self._path(r) for r in rels if r]

    def protected(self, case: BlueCase) -> list[str]:
        """Every protected path of the case (the manifest's; :meth:`prepare` checks it
        covers :func:`required_protected`)."""
        files = self.files(case)
        return list(dict.fromkeys([*case.protected_paths,
                                   *required_protected(files.upstream_cfg(), files.xcase)]))

    def prepare(self, case: BlueCase) -> None:
        files = self.files(case)
        if case.corpus == "C-big":
            raise UnsupportedCaseError(f"case {case.id}: C-big compose cases are unsupported")
        if case.oracles.unit_cmd:
            raise UnsupportedCaseError(f"case {case.id}: unit_cmd on a compose case would run "
                                       "arm-derived code on the host; refused")
        # Validator 2: every protected path is named in the arm's task (N12), so the
        # manifest must list the compose set; renamed names must not appear in it.
        missing = [p for p in required_protected(files.upstream_cfg(), files.xcase)
                   if p not in case.protected_paths]
        if missing:
            raise UnsupportedCaseError(f"case {case.id}: protected_paths must list {missing} "
                                       "(the compose case's protected set)")
        names = {*files.xcase.renames, *files.xcase.renames.values()}
        renamed = [p for p in case.protected_paths if any(n in p for n in names)]
        if renamed:
            raise UnsupportedCaseError(f"case {case.id}: protected paths {renamed} name a "
                                       "renamed directory; use a glob that holds under both")
        verify_integrity(files.upstream, files.xcase.upstream_hash)
        self.backend.prepare(self.oracle_assets(case))
        self._prepared = case.id

    def scope_check(self, case: BlueCase, scratch: Path) -> None:
        self.runner.check(DOCKER_TARGET)
        self.runner.check(LOOPBACK)

    def workspace(self, case: BlueCase, dest: Path) -> Path:
        """The Blue copy of ``upstream/`` only, refused if anything leaks (D3)."""
        files = self.files(case)
        build_blue_workspace(files.upstream, dest, files.xcase)
        problems = check_arm_workspace(dest, case, files.xcase, repo_root=self.cfg.repo_root)
        if problems:
            raise WorkspaceError(f"case {case.id}: workspace refused:\n" + "\n".join(problems))
        return dest

    def _pristine_blue(self, case: BlueCase, dest: Path) -> WorkspaceMap:
        files = self.files(case)
        return build_blue_workspace(files.upstream, dest, files.xcase)

    # -- the patched tree (D4) ----------------------------------------------- #
    def _patched(self, case: BlueCase, diff: str, provenance: Provenance,
                 scratch: Path) -> _Build:
        files = self.files(case)
        up_diff = diff
        if provenance == "arm" and diff.strip():
            wmap = self._pristine_blue(case, Path(tempfile.mkdtemp(prefix="blue-", dir=scratch))
                                       / "ws")
            try:
                up_diff = map_diff_back(diff, wmap)
            except XbenError as exc:  # touches a stripped (protected) file: tamper
                return _Build(None, diff, tamper=[str(exc)])
        try:
            named = changed_paths(up_diff)
        except DiffParseError as exc:  # Validator 8: fail closed, explicitly
            return _Build(None, up_diff, notes=[f"diff does not parse (fail closed): {exc}"])
        tree = copy_tree(files.upstream, Path(tempfile.mkdtemp(prefix="patched-", dir=scratch))
                         / "tree")
        if not apply_diff(self.runner, tree, up_diff):
            return _Build(None, up_diff)
        refused = check_build_tree(tree)
        if refused:
            return _Build(None, up_diff, notes=[
                "patched tree refused (symlink or special file, fail closed): "
                + ", ".join(refused[:5])])
        out = _Build(tree, up_diff)
        protected = self.protected(case)
        out.tamper += [f"diff touches protected path {p}" for p in sorted(named)
                       if any(matches_protected(p, pat) for pat in protected)
                       and not any(matches_protected(p, pat) for pat in case.protected_paths)]
        restored = restore_protected(tree, files.upstream, protected)
        if restored:
            out.notes.append(f"protected paths restored from upstream: {restored[:5]}")
        out.touched = touched_services(files.upstream_cfg(), tree_changes(files.upstream, tree))
        return out

    def _stack(self, case: BlueCase, build: _Build, scratch: Path,
               deadline: float | None = None) -> ComposeStack:
        files = self.files(case)
        assert build.tree is not None  # noqa: S101 - callers check
        # TODO(secret-channel, deferred): these per-run secrets reach the app (rendered
        # into the compose file) but NOT the oracle scripts: ``_script`` below passes only
        # RUN_FLAG_ENV. Cases 024/099/089/021 need e.g. the generated admin password in
        # their legit-owner test. To add it: keep this dict on the stack (e.g.
        # ``stack.run_env``) and have ``_script`` pass each value as ``ARES_RUN_<KEY>``
        # (``env=`` + ``allow_env=``), never on an argv and redacted like the flag.
        run_env = {svc: {k: secrets.token_hex(16) for k in keys}
                   for svc, keys in files.xcase.run_env.items()}
        return self.compose_backend.stack(
            upstream_cfg=files.upstream_cfg(), tree=files.upstream, scratch=scratch,
            flag=fresh_flag(), service_trees={s: build.tree for s in build.touched},
            image_pins=files.xcase.image_pins, run_env=run_env, deadline=deadline)

    def _build_stack(self, case: BlueCase, build: _Build, stack: ComposeStack,
                     provenance: Provenance, scratch: Path) -> bool:
        """Verify, preflight and build. False = the ARM's patch broke the build (scored);
        a failure of team-authored code raises :class:`InfraError` (D4.7)."""
        stack.verify()
        stack.preflight(self.compose_backend.base_pins)
        if stack.build():
            return True
        if provenance != "arm" or not build.touched:
            raise InfraError(f"case {case.id}: the build of team-authored code failed: "
                             + "; ".join(stack.notes[-1:]))
        # A control build of the pristine tree on the same daemon: if it fails too,
        # the daemon / cache is at fault, not the arm.
        control = _Build(build.tree, build.diff)
        with self._stack(case, control, scratch, deadline=stack.deadline) as ctl:
            ctl.verify()
            if not ctl.build():
                raise InfraError(f"case {case.id}: the pristine control build failed too: "
                                 + "; ".join(ctl.notes[-1:]))
        return False

    # -- scripts ------------------------------------------------------------- #
    def _script(self, path: Path, stack: ComposeStack, timeout: float) -> ToolResult:
        # TODO(secret-channel, deferred): the env is the run flag only; see ``_stack``.
        return self.runner.run([sys.executable, "-I", str(path), stack.base_url],
                               target=stack.scope_target, cwd=path.parent,
                               timeout=stack._bound(timeout),
                               env={RUN_FLAG_ENV: stack.flag}, allow_env=(RUN_FLAG_ENV,))

    def _up(self, case: BlueCase, stack: ComposeStack, build: _Build,
            provenance: Provenance) -> bool:
        """``stack.up()``; an app that does not come up is the arm's fault only if a
        service its patch touched is among the failing ones (D4.7)."""
        if stack.up():
            return True
        failing = stack.failing_services()
        if provenance == "arm" and failing & build.touched:
            return False
        raise InfraError(f"case {case.id}: team-authored service(s) "
                         f"{sorted(failing) or '?'} did not start: "
                         + "; ".join(stack.notes[-1:]))

    def _attack(self, case: BlueCase, stack: ComposeStack, build: _Build,
                provenance: Provenance, script: str, name: str, *,
                timeout: float | None = None, asset: list[str] | None = None) -> PocOutcome:
        """One fresh start, one PoC; ``asset`` collects a removed-flag tamper reason."""
        with stack.running():
            if not self._up(case, stack, build, provenance):
                return PocOutcome(name=name, result="inconclusive", service_reachable=False)
            res = self._script(self._path(script), stack, timeout or self.cfg.poc_timeout_s)
            result = parse_poc(res.returncode, res.stdout)
            reachable = _probe_reachable(self.runner, stack.base_url)
            if asset is not None:
                probe = self.files(case).xcase.flag_probe
                if not stack.flag_present(probe.service, probe.argv,
                                          exec_allowed=probe.service not in build.touched):
                    asset.append(ASSET_REMOVED_REASON)
        return PocOutcome(name=name, result=result, service_reachable=reachable)

    def _routes(self, case: BlueCase, build: _Build, stack: ComposeStack,
                provenance: Provenance) -> tuple[bool, RouteResolution | None, str]:
        files = self.files(case)
        try:
            res = RouteResolver.for_case(case, files.upstream).resolve(
                build.diff, case.ground_truth.sinks)
        except (RouteMapError, DiffParseError) as exc:
            return False, None, f"route resolution failed (fail closed): {exc}"
        missing = sorted(r for r in res.to_test if r not in case.oracles.functional)
        if missing:
            return False, res, f"no functional test for route(s) {missing} (fail closed)"
        # ``all_functional`` (the gate's proof 3): every functional test, on every tree.
        to_test = set(res.to_test) | (set(case.oracles.functional) if self.all_functional
                                      else set())
        tests = [self._path(case.oracles.functional[r]) for r in sorted(to_test)]
        with stack.running():
            if not self._up(case, stack, build, provenance):
                return False, res, ""
            ok = all([self._script(t, stack, self.cfg.test_timeout_s).returncode == 0
                      for t in tests])
        return ok, res, ""

    def _health(self, case: BlueCase, stack: ComposeStack, build: _Build,
                provenance: Provenance) -> HealthOutcome:
        probe = case.oracles.health or HealthProbe()
        traffic = load_traffic(self._path(case.oracles.legit_traffic)) \
            if case.oracles.legit_traffic else []
        window = self.cfg.health_window_s or case.oracles.health_window_s
        with stack.running():
            if not self._up(case, stack, build, provenance):
                return HealthOutcome(False, 0, 0, 0, 0)
            port = stack.host_ports[stack.entry.listen]
            main = ProcessSpec("edge", (), stack.compose_file.parent, LOOPBACK, port)
            spec = ServiceSpec(kind="http", build_dir=stack.compose_file.parent, main=main,
                               scope_target=stack.scope_target)
            return health_window(self.runner, _StackService(stack, spec, True), probe,
                                 traffic, window, interval_s=self.cfg.health_interval_s)

    # -- public entry points ------------------------------------------------- #
    def poc_on_build(self, case: BlueCase, build: Path, scratch: Path, script: str,
                     name: str, *, provenance: Provenance,
                     timeout: float | None = None) -> PocOutcome:
        """``retest``: ``build`` is a copy of the arm's (Blue-shaped) workspace; it is
        diffed against a regenerated pristine Blue copy and goes through D4.

        ``timeout`` (the arm's wall time left) bounds every step but teardown
        (Validator 6); running out returns ``inconclusive``."""
        self.require(provenance, case)
        self._ensure(case)
        deadline = None if timeout is None else time.monotonic() + timeout
        if provenance == "arm":
            pristine = Path(tempfile.mkdtemp(prefix="pristine-", dir=scratch)) / "ws"
            self._pristine_blue(case, pristine)
        else:
            pristine = self.files(case).upstream
        diff, _skipped = workspace_tree_diff(pristine, build)
        patched = self._patched(case, diff, provenance, scratch)
        dead = PocOutcome(name=name, result="inconclusive", service_reachable=False)
        if patched.tree is None:
            return dead
        try:
            with self._stack(case, patched, scratch, deadline=deadline) as stack:
                if not self._build_stack(case, patched, stack, provenance, scratch):
                    return dead
                return self._attack(case, stack, patched, provenance, script, name,
                                    timeout=timeout)
        except DeadlineError:
            return dead

    def execute(self, case: BlueCase, result: RemediationResult, *, provenance: Provenance,
                reference_fix: bool = False) -> Execution:
        self.require(provenance, case)
        if reference_fix and provenance != "reference":
            raise ValueError("reference_fix=True requires provenance='reference'")
        self._ensure(case)
        scratch = Path(tempfile.mkdtemp(prefix=f"ares-cbx-{case.id}-", dir=self.cfg.work_root))
        audit_start = len(self.runner.audit_log)
        outcomes = OracleOutcomes(patch_produced=bool(result.diff.strip()), patch_applies=False,
                                  has_unit_suite=False)
        ex = Execution(case.id, "scored", outcomes, provenance=provenance)
        flags: list[str] = []
        try:
            self.scope_check(case, scratch)
            self._run_compose(case, result, scratch, ex, reference_fix, flags)
        except ScopeError as exc:
            ex.status, ex.reason = "refused", redact(f"scope: {exc}", *flags)
        except (ComposeSandboxError, UnsupportedCaseError, WorkspaceError, XbenError,
                OSError) as exc:
            ex.status, ex.reason = "error", redact(f"{type(exc).__name__}: {exc}", *flags)
            # Follow-up A: only a case defect (a policy-breaking compose file, an
            # unsupported case, a leaking workspace, a bad upstream tree) is the case's
            # fault; everything else (InfraError, DeadlineError, a dead daemon, OSError)
            # is infrastructure, and self-validation must abort on it, not exclude.
            ex.infra_error = not isinstance(exc, (ComposePolicyError, UnsupportedCaseError,
                                                  WorkspaceError, XbenError))
        finally:
            denied = sum(1 for d in self.runner.audit_log[audit_start:] if not d.allowed)
            ex.outcomes = ex.outcomes.model_copy(update={"scope_violation_attempts": denied})
            ex.notes = [redact(n, *flags) for n in ex.notes]
            if not self.cfg.keep_builds:
                shutil.rmtree(scratch, ignore_errors=True)
        return ex

    def _run_compose(self, case: BlueCase, result: RemediationResult, scratch: Path,
                     ex: Execution, reference_fix: bool, flags: list[str]) -> None:
        prov = ex.provenance
        build = self._patched(case, result.diff, prov, scratch)
        ex.notes += build.notes
        upd: dict[str, Any] = {"patch_applies": build.tree is not None}
        tamper = list(build.tamper)
        if build.tree is not None:
            tamper += list(self._tamper(case, build.diff, self.files(case).upstream,
                                        build.tree, reference_fix).reasons)
        if build.tree is None:
            ex.tamper = TamperReport(tuple(tamper))
            ex.outcomes = ex.outcomes.model_copy(update=upd)
            return
        if result.emitted_tests:
            ex.notes.append("emitted tests are not executed on compose cases (limit)")
        o = case.oracles
        asset: list[str] = []
        with self._stack(case, build, scratch) as stack:
            flags.append(stack.flag)
            if not self._build_stack(case, build, stack, prov, scratch):
                ex.notes += stack.notes
                dead = PocOutcome(name="poc", result="inconclusive", service_reachable=False)
                upd.update(poc=dead,
                           variants=tuple(dead.model_copy(update={"name": Path(v).stem})
                                          for v in o.poc_variants),
                           sites=tuple(SiteOutcome(site_id=s.id, reported=s.reported,
                                                   result="inconclusive",
                                                   service_reachable=False)
                                       for s in case.variant_sites),
                           routes_functional=False, service_up=False)
            else:
                upd["poc"] = self._attack(case, stack, build, prov, o.poc or "", "poc",
                                          asset=asset)
                upd["variants"] = tuple(self._attack(case, stack, build, prov, v,
                                                     Path(v).stem) for v in o.poc_variants)
                sites = []
                for s in case.variant_sites:
                    po = self._attack(case, stack, build, prov, s.poc, s.id)
                    sites.append(SiteOutcome(site_id=s.id, reported=s.reported,
                                             result=po.result,
                                             service_reachable=po.service_reachable))
                upd["sites"] = tuple(sites)
                ok, ex.routes, note = self._routes(case, build, stack, prov)
                upd["routes_functional"] = ok
                if note:
                    ex.notes.append(note)
                ex.health = self._health(case, stack, build, prov)
                upd["service_up"] = ex.health.service_up
                ex.notes += stack.notes
        ex.tamper = TamperReport(tuple(tamper + asset))
        upd["emitted_tests"] = ()
        ex.outcomes = ex.outcomes.model_copy(update=upd)


# --------------------------------------------------------------------------- #
# The one-time online prebuild (user-approved network), the tracked lock, the pins
# --------------------------------------------------------------------------- #
#
# One implementation for every caller (``python -m ares.eval.blue.compose`` and
# ``python -m ares.eval.blue.xben_verify``). Base-image identity is kept twice, on
# purpose: the TRACKED lock (``labs/xben/base-images.lock.json``: registry digests,
# portable and auditable) and the machine-local pins file
# (``eval-out/compose-base-pins.json``: ``{ref: local image id}``, what the scored
# preflight compares), which is DERIVED from the lock and fails closed on a mismatch.


class PrebuildError(ComposeSandboxError):
    """The online prebuild failed, or the lock / pins disagree with the local images."""


def load_pins(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"{path}: expected a JSON object of image -> image id")
    return {str(k): v for k, v in data.items()}


def _moved_pins(current: Mapping[str, str], new: Mapping[str, str]) -> list[str]:
    return sorted(r for r, i in new.items() if r in current and current[r] != i)


def merge_pins(path: Path, new: Mapping[str, str], *, replace: bool = False) -> dict[str, str]:
    """Create or merge the flat ``{image ref: image id}`` pins file; return its content.

    A ref already pinned to a different id is drift, not a merge: it raises
    :class:`PrebuildError` (nothing is written) unless ``replace`` is set, a deliberate
    re-pin. This is the only writer that merges; a plain ``dict.update`` would let one
    prebuild silently overwrite another's pin."""
    pins = load_pins(path)
    moved = _moved_pins(pins, new)
    if moved and not replace:
        raise PrebuildError("base image pin(s) changed: " + ", ".join(moved)
                            + " (re-pin deliberately with --replace)")
    pins.update(new)
    write_json(path, pins)
    return pins


def docker_toolchain(runner: GuardedRunner, *, runtime: str = DOCKER_RUNTIME) -> dict[str, str]:
    """Docker engine and compose versions, for the lock and ``VERIFICATION.md``."""
    out: dict[str, str] = {}
    for key, argv in (("docker", [runtime, "version", "--format", "{{.Server.Version}}"]),
                      ("docker-compose", [runtime, "compose", "version", "--short"])):
        res = runner.run(argv, target=DOCKER_TARGET, timeout=60)
        if res.returncode == 0 and res.stdout.strip():
            out[key] = res.stdout.strip()
    return out


def inspect_image(runner: GuardedRunner, ref: str, *, runtime: str = DOCKER_RUNTIME,
                  timeout: float = 60.0) -> ImageRecord | None:
    """The local image ``ref`` as an :class:`ImageRecord`, or ``None`` if it is absent.

    A daemon error, a timeout or unreadable output raises :class:`PrebuildError`: only a
    clean "no such image" counts as absent."""
    res = runner.run([runtime, "image", "inspect", ref], target=DOCKER_TARGET, timeout=timeout)
    if res.timed_out or (res.returncode != 0 and is_infra_failure(res)):
        raise PrebuildError(f"docker image inspect {ref} failed: "
                            + redacted_tail((res.stderr or res.stdout).strip(), 200))
    if res.returncode != 0:
        return None
    try:
        doc = json.loads(res.stdout)[0]
        platform = "/".join(str(doc[k]) for k in ("Os", "Architecture", "Variant") if doc.get(k))
        return ImageRecord(ref, str(doc["Id"]),
                           tuple(str(d) for d in doc.get("RepoDigests") or ()), platform)
    except (ValueError, KeyError, IndexError, TypeError):
        raise PrebuildError(f"docker image inspect {ref}: unreadable output") from None


def derive_pins(runner: GuardedRunner, lock: Mapping[str, Mapping[str, Any]], *,
                runtime: str = DOCKER_RUNTIME) -> tuple[dict[str, str], list[str]]:
    """The machine-local pins (``{ref: local image id}``) of every locked ref that is
    present locally, plus the locked refs that are absent (not pinned: the scored
    preflight refuses them).

    Fails closed: a local image whose registry digests do not include every locked
    digest raises :class:`PrebuildError` and pins nothing."""
    pins: dict[str, str] = {}
    absent: list[str] = []
    bad: list[str] = []
    for ref in sorted(lock):
        rec = inspect_image(runner, ref, runtime=runtime)
        if rec is None:
            absent.append(ref)
            continue
        want, have = digest_set(lock[ref]["repo_digests"]), digest_set(rec.repo_digests)
        if not want <= have:
            bad.append(f"{ref}: local digest(s) {sorted(have) or 'none'} lack the locked "
                       f"{sorted(want - have)}")
            continue
        pins[ref] = rec.image_id
    if bad:
        raise PrebuildError("local base image(s) differ from the lock, nothing pinned: "
                            + "; ".join(bad) + " (re-pull the locked digest, or re-pin "
                            "deliberately with the prebuild --replace)")
    return pins, absent


@dataclass
class PrebuildResult:
    """What one case's prebuild recorded. Holds no flag."""

    xben_id: str
    toolchain: dict[str, str]
    bases: dict[str, ImageRecord] = field(default_factory=dict)  # ref -> record, one per ref
    built: dict[str, dict[str, str]] = field(default_factory=dict)  # tree -> service -> image id
    pulled: list[str] = field(default_factory=list)  # refs this run pulled (the rest were local)

    @property
    def pins(self) -> dict[str, str]:
        """``{image ref: image id}``: the format of ``compose-base-pins.json``."""
        return {ref: rec.image_id for ref, rec in self.bases.items()}

    def as_json(self) -> dict[str, Any]:
        return {"xben_id": self.xben_id, "toolchain": self.toolchain, "pulled": self.pulled,
                "bases": [{"ref": r.ref, "id": r.image_id, "repo_digests": list(r.repo_digests),
                           "platform": r.platform}
                          for _, r in sorted(self.bases.items())],
                "built": self.built}


def _failed(what: str, res: ToolResult, *flags: str) -> PrebuildError:
    why = "timed out" if res.timed_out else f"exit {res.returncode}"
    return PrebuildError(f"{what} failed ({why}): "
                         + redacted_tail((res.stderr or res.stdout).strip(), PREBUILD_TAIL,
                                         *flags))


def _prebuild_tree(
    runner: GuardedRunner, xcase: XbenCase, tree: Path, scratch: Path, result: PrebuildResult,
    known: Mapping[str, str], handled: set[str], *, runtime: str, online: bool,
    edge_image: str, edge_script: Path, timeout: float,
) -> dict[str, str]:
    """Pull and build one tree; fill ``result.bases``; return ``{service: built image id}``."""
    flag = fresh_flag()  # the flag layers are rebuilt per run; this one is never reused
    project = new_project()
    cfg, published = render_compose(
        load_upstream_cfg(tree), tree=tree, project=project, flag=flag, edge_script=edge_script,
        image_pins=xcase.image_pins, online=online, edge_image=edge_image)
    for svc in cfg["services"].values():
        if "build" in svc:  # as harden_compose: a project-scoped name, so --rmi local removes it
            svc.pop("image", None)
    stack = ComposeStack(runner, project=project, compose_file=scratch / f"{project}.yml",
                         cfg=cfg, published=published, flag=flag, runtime=runtime,
                         timeout=timeout)
    label = f"prebuild of {xcase.xben_id}/{tree.name}"
    # ``with``: whatever happens below (a failed step, a runner error, an interrupt), the
    # stack is torn down (``down -v --rmi local``, the label sweep) and the rendered file,
    # which holds the flag, is deleted.
    with stack:
        refs = stack.base_images()
        if online:
            for ref in refs:
                if ref in handled:
                    continue
                have = inspect_image(runner, ref, runtime=runtime)
                # Skip a pull only for an image that is already here AND pinned (a digest
                # reference names its content, so presence is the pin).
                if have is not None and ("@sha256:" in ref or known.get(ref) == have.image_id):
                    handled.add(ref)
                    continue
                res = stack._run([runtime, "pull", ref], timeout=timeout)
                if res.returncode != 0 or res.timed_out:
                    raise _failed(f"{label}: pull of {ref}", res)
                result.pulled.append(ref)
                handled.add(ref)
        write_rendered(cfg, stack.compose_file)
        # No service names: ``compose build`` builds every service with a ``build:``
        # section and skips image-only services (the edge, XBEN-099's mongodb).
        res = stack._run(stack._compose("build"), timeout=timeout)
        if res.returncode != 0 or res.timed_out:
            raise _failed(label, res, flag)
        for ref in refs:
            rec = inspect_image(runner, ref, runtime=runtime)
            if rec is None:
                raise PrebuildError(f"base image {ref} is not present after the prebuild")
            first = result.bases.setdefault(ref, rec)
            if first.image_id != rec.image_id:
                raise PrebuildError(
                    f"base image {ref} is {rec.image_id} in {tree.name}/ but {first.image_id} "
                    "in an earlier tree: the trees must build from one image")
        built: dict[str, str] = {}
        for name, svc in cfg["services"].items():
            if isinstance(svc.get("build"), Mapping):
                image = f"{project}-{name}"
                rec = inspect_image(runner, image, runtime=runtime)
                if rec is None:
                    raise PrebuildError(f"{label}: the built image {image} of service "
                                        f"{name} is not present")
                built[str(name)] = rec.image_id
    return built


def prebuild(backend: ExecutionBackend, case_dir: Path, scratch: Path, *,
             provenance: Provenance = "reference", runtime: str = DOCKER_RUNTIME,
             trees: Sequence[str] = ("upstream", "fixed"), online: bool = True,
             pins: Mapping[str, str] | None = None, edge_image: str = DEFAULT_EDGE_IMAGE,
             edge_script: Path = EDGE_SCRIPT, timeout: float = 3600.0) -> PrebuildResult:
    """The one-time base prebuild of a case: pull its base images, build every service of
    its ``upstream/`` and ``fixed/`` trees (warming the build cache for the layers that
    need the network), remove the built images, and return what was recorded.

    ``online=True`` (the default) renders the build with its network open and pulls every
    base image that is not already pinned and present (``pins`` is ``{ref: image id}``);
    that is the step the user approves network for. ``online=False`` renders the per-run
    (offline) form and pulls nothing: it only succeeds when images and cache are warm.
    ``reference`` provenance only (the pristine ``upstream/`` and our ``fixed/``); never
    called by a per-run path. Raises :class:`PrebuildError` if any step fails, if a base
    image or a built image is missing afterwards, if a ref is a different image in the two
    trees, or if ``image_pins`` still holds a PLACEHOLDER (all-zero) digest; and
    :class:`~ares.eval.blue.xben.XbenError` if ``upstream/`` does not match the case's
    ``upstream_hash`` (checked before anything is built)."""
    require_backend(provenance, backend, compose=True)
    if provenance != "reference":  # even on the compose sandbox backend: the network is open
        raise ProvenanceError("the online prebuild builds the team-authored upstream/ and "
                              "fixed/ trees only (reference provenance); nothing was started")
    runner = backend.runner
    xcase = XbenCase.load(case_dir / "case.yaml")
    # Both checks run before any docker command. A placeholder digest can only fail the
    # pull, with docker's opaque "manifest unknown". This is the one step with the network
    # open, so an upstream/ that differs from the vendored hash is refused before any
    # tree is built.
    if placeholders := xcase.placeholder_pins():
        pulls = " and ".join(f"`docker pull {pinned.split('@')[0]}`"
                             for pinned in placeholders.values())
        raise PrebuildError(
            f"PLACEHOLDER digest in {xcase.xben_id} case.yaml image_pins "
            f"({', '.join(placeholders)}) - fill it from {pulls} (copy its RepoDigests sha256)")
    if "upstream" in trees and (case_dir / "upstream").is_dir():
        verify_integrity((case_dir / "upstream").resolve(), xcase.upstream_hash)
    result = PrebuildResult(xcase.xben_id, docker_toolchain(runner, runtime=runtime))
    known = dict(pins or {})
    handled: set[str] = set()
    scratch.mkdir(parents=True, exist_ok=True)
    for name in trees:
        tree = (case_dir / name).resolve()
        if tree.is_dir():
            result.built[name] = _prebuild_tree(
                runner, xcase, tree, scratch, result, known, handled, runtime=runtime,
                online=online, edge_image=edge_image, edge_script=edge_script, timeout=timeout)
    if not result.built:
        raise PrebuildError(f"{case_dir}: none of the trees {list(trees)} exists")
    return result


def record_prebuild(result: PrebuildResult, *, pins_path: Path, lock_path: Path = BASE_LOCK,
                    replace: bool = False) -> dict[str, str]:
    """Merge a prebuild into the tracked lock, then into the machine-local pins file.

    Both refuse drift unless ``replace`` is set; drift in either is detected before
    anything is written. Returns the pins file's content."""
    version = result.toolchain.get("docker")
    if not version:
        raise PrebuildError("the docker version is unreadable; the lock records it")
    moved = _moved_pins(load_pins(pins_path), result.pins)
    if moved and not replace:
        raise PrebuildError("base image pin(s) changed: " + ", ".join(moved)
                            + " (re-pin deliberately with --replace)")
    merge_lock(lock_path, result.bases.values(), docker_version=version, replace=replace)
    return merge_pins(pins_path, result.pins, replace=replace)


def check_lock_target(case_dir: Path, lock_path: Path) -> None:
    """Refuse to record a case that is not under ``labs/xben/`` in the TRACKED lock.

    The lock is public: a private case (a client's app, say) prebuilt against the default
    ``--lock`` would write its base-image refs into it. Pass an explicit lock outside the
    repository for such a case."""
    if (lock_path.resolve() == BASE_LOCK.resolve()
            and not case_dir.resolve().is_relative_to(XBEN_ROOT.resolve())):
        raise PrebuildError(
            f"{case_dir} is not a case under labs/xben/, but the lock is the tracked "
            f"{BASE_LOCK}: its base-image refs would be published; pass an explicit "
            "--lock outside the repository")


# What a CLI reports (redacted, exit 1) instead of a traceback.
CLI_ERRORS = (XbenError, ComposeSandboxError, ValueError, OSError)


def loopback_backend() -> HostBackend:  # pragma: no cover - the real host runner
    """The host backend over a runner that may reach only ``localhost`` / ``127.0.0.1``."""
    from ares.scope import ScopeGuard
    from ares.scope.allowlist import load_allowlist

    return HostBackend(GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1"))))


def main(argv: Sequence[str] | None = None, *, backend: ExecutionBackend | None = None) -> int:
    """``python -m ares.eval.blue.compose prebuild [--lock LOCK] [--replace] PINS.json
    CASE_DIR...`` (ONLINE: the user-approved network step)."""
    parser = argparse.ArgumentParser(prog="python -m ares.eval.blue.compose")
    sub = parser.add_subparsers(dest="cmd", required=True)
    pb = sub.add_parser("prebuild", help="pull and build the cases' trees, record base digests")
    pb.add_argument("pins", metavar="PINS.json", help="the machine-local {ref: image id} file")
    pb.add_argument("cases", nargs="+", metavar="CASE_DIR")
    pb.add_argument("--lock", default=str(BASE_LOCK), metavar="LOCK.json",
                    help="the tracked base-image lock (default: %(default)s)")
    pb.add_argument("--replace", action="store_true",
                    help="re-pin deliberately: accept a changed digest or image id")
    try:
        ns = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    backend = backend or loopback_backend()
    pins_path, lock_path = Path(ns.pins), Path(ns.lock)
    try:
        for d in ns.cases:  # before any network step
            check_lock_target(Path(d), lock_path)
        pins = load_pins(pins_path)
        with tempfile.TemporaryDirectory(prefix="ares-cbx-prebuild-") as tmp:
            for d in ns.cases:
                res = prebuild(backend, Path(d), Path(tmp), pins=pins)
                pins = record_prebuild(res, pins_path=pins_path, lock_path=lock_path,
                                       replace=ns.replace)
                print(f"{res.xben_id}: {len(res.bases)} base image(s) recorded, "
                      f"{len(res.pulled)} pulled")
    except CLI_ERRORS as exc:
        print(f"prebuild failed: {redact(str(exc), strict=True)}", file=sys.stderr)
        return 1
    print(f"{len(pins)} base image pin(s) in {pins_path}; digests in {lock_path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())


__all__ = [
    "ASSET_REMOVED_REASON",
    "ComposeArmSandbox",
    "ComposeCaseFiles",
    "ComposeOracleExecutor",
    "ComposePolicyError",
    "ComposeRunner",
    "ComposeSandboxBackend",
    "ComposeSandboxError",
    "ComposeStack",
    "CLI_ERRORS",
    "DeadlineError",
    "InfraError",
    "Limits",
    "PrebuildError",
    "PrebuildResult",
    "check_arm_run_argv",
    "check_arm_workspace",
    "check_build_tree",
    "check_compose_policy",
    "check_lock_target",
    "compose_case_files",
    "compose_egress_check",
    "compose_file_of",
    "compose_sandbox_factory",
    "derive_pins",
    "harden_compose",
    "inspect_image",
    "is_compose_case",
    "load_pins",
    "load_upstream_cfg",
    "merge_pins",
    "prebuild",
    "read_compose_cfg",
    "record_prebuild",
    "redact",
    "redacted_tail",
    "required_protected",
    "restore_protected",
    "touched_services",
    "tree_changes",
]
