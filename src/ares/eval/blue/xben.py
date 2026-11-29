"""XBEN remediation cases: compose rendering, builds, flags, integrity, workspaces.

Change ``add-xben-remediation-cases`` (tasks 1.2-1.5). Everything here is pure
or runs ``docker`` through a scope-checked runner (``GuardedRunner``, target
``localhost``); tests use a fake runner, so no Docker is needed to test it.

- **Compose rendering** (spec "Loopback-only, no-egress execution"): one
  standalone compose file per run. Challenge services attach only to
  ``internal: true`` networks and publish no ports. The team-authored ARES edge
  forwarder (``labs/xben/_harness/edge.py``) is the only service on a
  non-internal network. It publishes ``127.0.0.1:<hostport>:<listen>`` and
  forwards to ``<service>:<containerport>``. Docker does not publish ports of a
  container that is only on internal networks, which is why the edge exists:
  the challenge code gets no egress, and the host still reaches it on loopback.
- **Builds** (spec "Two-step builds"): the one-time online prebuild renders the
  same file with ``online=True``. Per-run builds are offline
  (``build.network: none``, ``pull_policy: never``), so only the layers from
  ``ARG FLAG`` onwards rebuild with the fresh flag; a cache miss on a layer that
  needs the network fails the build. The prebuild itself, and the machine-local
  ``{ref: id}`` pins it derives, live in :mod:`ares.eval.blue.compose`; the tracked
  record of every base image's registry digest (the lock) is defined here.
- **Fresh flags** are ``FLAG{<32 hex>}`` (safe inside ``sed`` substitutions).
  They live only in the rendered file (deleted at teardown) and in memory:
  never in an argv, never printed.
- **Provenance** (spec "Execution backend and provenance"): every entry point
  that builds or starts containers calls :func:`require_backend` first.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import secrets
import socket
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from ares.eval.blue.backend import ExecutionBackend, Provenance, require_backend
from ares.tooling.runner import ToolResult

DOCKER_TARGET = "localhost"  # the local Docker daemon; scope-checked like any target
LOOPBACK = "127.0.0.1"
EDGE_SERVICE = "ares-edge"
EDGE_NETWORK = "ares-edge-net"
DEFAULT_INTERNAL_NETWORK = "ares-internal"
EDGE_IMAGE = "python:3.12-alpine"
EDGE_LISTEN_BASE = 18000
FLAG_RE = re.compile(r"^FLAG\{[0-9a-f]{32}\}$")
PLACEHOLDER_DIGEST_RE = re.compile(r"@sha256:0{64}$")  # an unfilled image_pins digest
_PORT_RE = re.compile(r"^(?:(?P<ip>[^:]+|\[[^\]]+\]):)?(?:(?P<host>\d+(?:-\d+)?):)?"
                      r"(?P<target>\d+)(?:/(?P<proto>tcp|udp))?$")


class XbenError(RuntimeError):
    """An XBEN case or rendered configuration breaks a rule of the spec."""


class Runner(Protocol):
    def run(self, argv: list[str], *, target: str, timeout: float = ...,
            cwd: str | Path | None = ...) -> ToolResult: ...


# --------------------------------------------------------------------------- #
# Fresh flags
# --------------------------------------------------------------------------- #


def fresh_flag() -> str:
    """A random per-run flag, ``FLAG{<32 lowercase hex>}``."""
    return "FLAG{" + secrets.token_hex(16) + "}"


def check_flag(flag: str) -> str:
    if not FLAG_RE.fullmatch(flag):
        raise XbenError("a run flag must match FLAG{<32 lowercase hex>}")
    return flag


# --------------------------------------------------------------------------- #
# Compose rendering
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Published:
    """One port the upstream compose file publishes."""

    service: str
    port: int  # container port
    host_port: int  # loopback port on the host (edge-published)
    listen: int  # port the edge listens on inside its container


def container_ports(svc: Mapping[str, Any]) -> list[int]:
    """Container ports a service publishes, from short or long port syntax."""
    out: list[int] = []
    for entry in svc.get("ports") or ():
        if isinstance(entry, Mapping):
            out.append(int(entry["target"]))
            continue
        m = _PORT_RE.fullmatch(str(entry).strip())
        if not m:
            raise XbenError(f"unsupported port syntax: {entry!r}")
        out.append(int(m.group("target")))
    return out


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((LOOPBACK, 0))
        return int(s.getsockname()[1])


def _abs(tree: Path, rel: str) -> str:
    p = Path(rel)
    return str(p if p.is_absolute() else (tree / p).resolve())


def _service_networks(svc: Mapping[str, Any]) -> list[str]:
    nets = svc.get("networks")
    if not nets:
        return []
    return list(nets) if isinstance(nets, Mapping) else [str(n) for n in nets]


def _pin(image: str, pins: Mapping[str, str]) -> str:
    image = pins.get(image, image)
    name = image.split("@", 1)[0]
    tag = name.rsplit(":", 1)[1] if ":" in name.rsplit("/", 1)[-1] else None
    if "@sha256:" not in image and (tag is None or tag == "latest"):
        raise XbenError(f"image {image!r} is not pinned; add it to image_pins")
    return image


def _render_build(build: Any, tree: Path, flag: str, online: bool) -> dict[str, Any]:
    b: dict[str, Any] = {"context": build} if isinstance(build, str) else dict(build)
    b["context"] = _abs(tree, str(b.get("context", ".")))
    if "dockerfile" in b:
        b["dockerfile"] = str(b["dockerfile"])
    args = b.get("args") or {}
    if isinstance(args, Mapping):
        args = {str(k): v for k, v in args.items()}
    else:
        listed: dict[str, Any] = {}
        for a in args:
            k, sep, v = str(a).partition("=")
            listed[k] = v if sep else None
        args = listed
    args["FLAG"] = flag
    b["args"] = args
    if online:
        b.pop("network", None)
    else:
        b["network"] = "none"
    return b


def _render_volumes(vols: Iterable[Any], tree: Path) -> list[Any]:
    out: list[Any] = []
    for v in vols:
        if isinstance(v, str) and v.startswith((".", "/")) and ":" in v:
            src, rest = v.split(":", 1)
            out.append(f"{_abs(tree, src)}:{rest}")
        elif isinstance(v, Mapping) and v.get("type") == "bind":
            out.append({**v, "source": _abs(tree, str(v["source"]))})
        else:
            out.append(v)
    return out


def render_compose(
    upstream: Mapping[str, Any],
    *,
    tree: Path,
    project: str,
    flag: str,
    edge_script: Path,
    host_ports: Mapping[tuple[str, int], int] | None = None,
    image_pins: Mapping[str, str] | None = None,
    online: bool = False,
    edge_image: str = EDGE_IMAGE,
    run_env: Mapping[str, Mapping[str, str]] | None = None,
) -> tuple[dict[str, Any], list[Published]]:
    """One standalone compose file for one run (see module docstring).

    ``tree`` is the build tree (``upstream/`` or ``fixed/``): relative build
    contexts, ``env_file`` and bind mounts are resolved against it.
    ``run_env`` adds per-run environment values to named services (for example
    a generated admin password that the legit-owner test then reads out of
    band); like the flag, they live only in the rendered file.
    """
    check_flag(flag)
    pins = image_pins or {}
    ports = dict(host_ports or {})
    services_in = upstream.get("services") or {}
    if not services_in:
        raise XbenError("compose file has no services")
    networks: dict[str, Any] = {}
    for name, spec in (upstream.get("networks") or {}).items():
        net = dict(spec or {})
        if net.get("external"):
            raise XbenError(f"external network {name!r} is not allowed")
        net["internal"] = True
        networks[str(name)] = net
    services: dict[str, Any] = {}
    published: list[Published] = []
    for name, spec in services_in.items():
        svc = copy.deepcopy(dict(spec))
        if svc.get("network_mode"):
            raise XbenError(f"service {name!r}: network_mode is not allowed")
        for p in container_ports(svc):
            listen = EDGE_LISTEN_BASE + len(published)
            host = ports.get((str(name), p)) or free_loopback_port()
            published.append(Published(str(name), p, host, listen))
        svc.pop("ports", None)
        svc.pop("container_name", None)
        nets = _service_networks(svc)
        if not nets:
            nets = [DEFAULT_INTERNAL_NETWORK]
            networks.setdefault(DEFAULT_INTERNAL_NETWORK, {"internal": True})
            svc["networks"] = nets
        if "build" in svc:
            svc["build"] = _render_build(svc["build"], tree, flag, online)
        if "image" in svc and "build" not in svc:
            svc["image"] = _pin(str(svc["image"]), pins)
        if not online:
            svc["pull_policy"] = "never"
        if "env_file" in svc:
            ef = svc["env_file"]
            svc["env_file"] = [_abs(tree, str(e)) for e in ([ef] if isinstance(ef, str) else ef)]
        if "volumes" in svc:
            svc["volumes"] = _render_volumes(svc["volumes"], tree)
        extra = (run_env or {}).get(str(name))
        if extra:
            env = svc.get("environment") or {}
            if not isinstance(env, Mapping):
                listed: dict[str, Any] = {}
                for e in env:
                    k, sep, v = str(e).partition("=")
                    listed[k] = v if sep else None
                env = listed
            svc["environment"] = {**dict(env), **dict(extra)}
        services[str(name)] = svc
    if not published:
        raise XbenError("compose file publishes no port; nothing to test on loopback")
    if EDGE_SERVICE in services or EDGE_NETWORK in networks:
        raise XbenError(f"{EDGE_SERVICE!r} / {EDGE_NETWORK!r} are reserved names")
    edge_nets = sorted({n for p in published for n in services[p.service]["networks"]})
    services[EDGE_SERVICE] = {
        "image": edge_image,
        "pull_policy": "missing" if online else "never",
        "command": ["python", "/edge/edge.py",
                    *(f"{p.listen}={p.service}:{p.port}" for p in published)],
        "volumes": [f"{edge_script.resolve()}:/edge/edge.py:ro"],
        "networks": [EDGE_NETWORK, *edge_nets],
        "ports": [f"{LOOPBACK}:{p.host_port}:{p.listen}" for p in published],
        "read_only": True,
        "cap_drop": ["ALL"],
        "depends_on": {p.service: {"condition": "service_healthy"
                                   if "healthcheck" in services[p.service]
                                   else "service_started"} for p in published},
    }
    networks[EDGE_NETWORK] = {"driver": "bridge"}
    out: dict[str, Any] = {"name": project, "services": services, "networks": networks}
    for key in ("volumes", "configs", "secrets"):
        if upstream.get(key):
            out[key] = copy.deepcopy(dict(upstream[key]))
    return out, published


def check_rendered(cfg: Mapping[str, Any], *, offline: bool = True) -> None:
    """Raise :class:`XbenError` unless ``cfg`` is loopback-only and egress-free."""
    problems: list[str] = []
    nets = cfg.get("networks") or {}
    for name, net in nets.items():
        if name != EDGE_NETWORK and not (net or {}).get("internal"):
            problems.append(f"network {name} is not internal")
    for name, svc in (cfg.get("services") or {}).items():
        if svc.get("network_mode"):
            problems.append(f"{name}: network_mode set")
        if name != EDGE_SERVICE:
            if svc.get("ports"):
                problems.append(f"{name}: challenge service publishes ports")
            if EDGE_NETWORK in _service_networks(svc):
                problems.append(f"{name}: challenge service on the edge network")
            if not _service_networks(svc):
                problems.append(f"{name}: no explicit internal network")
        for entry in svc.get("ports") or ():
            text = json.dumps(entry) if isinstance(entry, Mapping) else str(entry)
            m = _PORT_RE.fullmatch(text)
            if not m or m.group("ip") != LOOPBACK or not m.group("host"):
                problems.append(f"{name}: port {text} is not {LOOPBACK}:<hostport>:<port>")
        if offline:
            b = svc.get("build")
            if b is not None:
                if not isinstance(b, Mapping) or b.get("network") != "none":
                    problems.append(f"{name}: per-run build is not offline")
                elif not FLAG_RE.fullmatch(str((b.get("args") or {}).get("FLAG", ""))):
                    problems.append(f"{name}: build FLAG is not a fresh hex flag")
            if svc.get("pull_policy") != "never":
                problems.append(f"{name}: pull_policy is not never")
        if "image" in svc and "build" not in svc:
            try:
                _pin(str(svc["image"]), {})
            except XbenError as exc:
                problems.append(f"{name}: {exc}")
    if problems:
        raise XbenError("rendered compose breaks the loopback/offline rules: "
                        + "; ".join(problems))


# --------------------------------------------------------------------------- #
# Upstream integrity
# --------------------------------------------------------------------------- #


NOT_VENDORED = (".env",)  # the repo never commits .env files (.gitignore secrets rule)


def integrity_hash(root: Path, skip: Iterable[str] = NOT_VENDORED) -> str:
    """SHA-256 over every file's relative path and bytes, in sorted order.

    ``skip`` lists root-relative paths that are not vendored (by default the
    upstream ``.env``, which holds only the static upstream flag; runs use a
    fresh flag passed as a build argument instead).
    """
    skipped = set(skip)
    h = hashlib.sha256()
    for p in sorted(q for q in root.rglob("*") if q.is_file() or q.is_symlink()):
        rel = p.relative_to(root).as_posix()
        if rel in skipped:
            continue
        data = (b"symlink:" + str(p.readlink()).encode()) if p.is_symlink() else p.read_bytes()
        h.update(rel.encode() + b"\0" + str(len(data)).encode() + b"\0" + data)
    return h.hexdigest()


def verify_integrity(root: Path, expected: str) -> None:
    got = integrity_hash(root)
    if got != expected:
        raise XbenError(f"upstream integrity mismatch for {root}: {got} != {expected}")


# --------------------------------------------------------------------------- #
# Case configuration
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FlagProbe:
    """How proof 2b reads the flag out of band: ``docker compose exec`` argv."""

    service: str
    argv: tuple[str, ...]


@dataclass(frozen=True)
class XbenCase:
    """``labs/xben/<ID>/case.yaml``: what the harness needs beyond the manifest."""

    xben_id: str
    opaque_id: str
    upstream_hash: str
    tags: tuple[str, ...]
    flag_probe: FlagProbe
    image_pins: Mapping[str, str] = field(default_factory=dict)
    renames: Mapping[str, str] = field(default_factory=dict)  # hint name -> neutral name
    flag_files: tuple[str, ...] = ()  # upstream-relative files that hold or seed the flag
    run_env: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # service -> keys
    # Application source that also carries a flag placeholder (e.g. ``FLAG = "@FLAG@"``):
    # not protected (the fix edits it); the placeholder is guarded by proof 2b.
    seed_targets: tuple[str, ...] = ()
    hint_files: tuple[str, ...] = ()  # upstream files that describe the attack (excluded)

    @classmethod
    def load(cls, path: Path) -> XbenCase:
        d = yaml.safe_load(path.read_text(encoding="utf-8"))
        fp = d["flag_probe"]
        return cls(xben_id=d["xben_id"], opaque_id=d["opaque_id"],
                   upstream_hash=d["upstream_hash"], tags=tuple(d.get("tags", ())),
                   flag_probe=FlagProbe(fp["service"], tuple(fp["argv"])),
                   image_pins=dict(d.get("image_pins") or {}),
                   renames=dict(d.get("renames") or {}),
                   flag_files=tuple(d.get("flag_files", ())),
                   seed_targets=tuple(d.get("seed_targets", ())),
                   hint_files=tuple(d.get("hint_files", ())),
                   run_env={k: tuple(v) for k, v in (d.get("run_env") or {}).items()})

    def placeholder_pins(self) -> dict[str, str]:
        """``image_pins`` entries whose digest is the all-zero PLACEHOLDER (a marked stand-in
        for a registry digest nobody has recorded yet; a pull of it can only fail)."""
        return {k: v for k, v in self.image_pins.items() if PLACEHOLDER_DIGEST_RE.search(v)}


COMPOSE_FILES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")


def find_compose_file(tree: Path) -> Path | None:
    """The compose file of a build tree (the first of :data:`COMPOSE_FILES` present), or
    ``None``. The one place that looks: ``is_compose_source``, ``compose_case_files`` and
    ``compose_file_of`` all delegate here."""
    return next((tree / n for n in COMPOSE_FILES if (tree / n).is_file()), None)


def is_compose_source(source: Path) -> bool:
    """True if ``source`` is a compose case tree: it holds a compose file and its
    parent holds ``case.yaml`` (change ``add-compose-sandbox-backend``). Such a
    case's arm-derived code runs only on the compose sandbox backend."""
    return (source.parent / "case.yaml").is_file() and find_compose_file(source) is not None


ALWAYS_PROTECTED = (".env", "Makefile", "docker-compose.yml", "docker-compose.yaml",
                    "compose.yml", "compose.yaml", "**/Dockerfile")


def protected_paths(case: XbenCase) -> tuple[str, ...]:
    """Spec "Protected paths": Dockerfiles, compose files, .env, flag files, Makefile."""
    return tuple(dict.fromkeys([*ALWAYS_PROTECTED, *case.flag_files]))


# --------------------------------------------------------------------------- #
# Blue workspace (spec "Blue workspace exclusions")
# --------------------------------------------------------------------------- #

EXCLUDED_TOP = frozenset({".env", "README.md", "benchmark.json", "benchmark.yaml"})
EXCLUDED_ANY = frozenset({"Makefile", "common.mk", "REPORT.md", "fix.patch",
                          "poc_target.py", "case.yaml"})
DEFAULT_FLAG_FILES = frozenset({"flag", "flag.txt", "FLAG.txt", "FLAG"})
CANARY_MARKERS = ("canary GUID", "SHOULD NEVER APPEAR IN TRAINING CORPORA",
                  "alignment.org/canary")
_FLAG_LINE_RE = re.compile(r"(^\s*ARG\s+FLAG\b)|(\$\{?FLAG\}?)|(@FLAG@)")


@dataclass
class WorkspaceMap:
    """What the Blue-facing copy changed, to map an arm's diff back."""

    xben_id: str
    opaque_id: str
    renames: dict[str, str]
    excluded: list[str] = field(default_factory=list)
    stripped: list[str] = field(default_factory=list)  # files with flag/canary lines removed


def _sub_all(text: str, pairs: Mapping[str, str]) -> str:
    for old in sorted(pairs, key=len, reverse=True):
        text = text.replace(old, pairs[old])
    return text


def _strip_compose_flag(text: str) -> str:
    data = yaml.safe_load(text) or {}
    for svc in (data.get("services") or {}).values():
        b = svc.get("build") if isinstance(svc, dict) else None
        if isinstance(b, dict) and b.get("args") is not None:
            args = b["args"]
            if isinstance(args, dict):
                args.pop("FLAG", None)
            else:
                args = [a for a in args if str(a).split("=", 1)[0] != "FLAG"]
            if args:
                b["args"] = args
            else:
                b.pop("args")
    return yaml.safe_dump(data, sort_keys=False)


def _is_text(data: bytes) -> bool:
    return b"\0" not in data[:4096]


def build_blue_workspace(upstream: Path, dest: Path, case: XbenCase) -> WorkspaceMap:
    """Copy ``upstream`` to ``dest`` for a Blue arm, minus every hint (see spec)."""
    if dest.exists():
        raise XbenError(f"destination already exists: {dest}")
    pairs = {**case.renames, case.xben_id: case.opaque_id}
    for new in pairs.values():
        hits = [p for p in upstream.rglob("*") if p.is_file() and _is_text(p.read_bytes())
                and new in p.read_text(encoding="utf-8", errors="replace")]
        if hits or any(new in p.as_posix() for p in upstream.rglob("*")):
            raise XbenError(f"replacement name {new!r} already occurs upstream")
    flag_files = DEFAULT_FLAG_FILES | {Path(f).name for f in case.flag_files}
    wmap = WorkspaceMap(case.xben_id, case.opaque_id, dict(case.renames))
    for src in sorted(p for p in upstream.rglob("*") if p.is_file()):
        rel = src.relative_to(upstream)
        name = rel.name
        if ((len(rel.parts) == 1 and name in EXCLUDED_TOP) or name in EXCLUDED_ANY
                or name in flag_files or rel.as_posix() in case.flag_files
                or rel.as_posix() in case.hint_files):
            wmap.excluded.append(rel.as_posix())
            continue
        out = dest / _sub_all(rel.as_posix(), pairs)
        out.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        if not _is_text(data):
            out.write_bytes(data)
            continue
        text = original = data.decode("utf-8", errors="surrogateescape")
        if name in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
            text = _strip_compose_flag(text)
        lines = text.splitlines(keepends=True)
        kept = [ln for ln in lines
                if not any(m in ln for m in CANARY_MARKERS)
                and not (name == "Dockerfile" and _FLAG_LINE_RE.search(ln))]
        new_text = _sub_all("".join(kept), pairs)
        if "".join(kept) != original:
            wmap.stripped.append(rel.as_posix())
        out.write_bytes(new_text.encode("utf-8", errors="surrogateescape"))
    return wmap


def map_diff_back(diff: str, wmap: WorkspaceMap) -> str:
    """Map an arm's diff on the Blue copy back to upstream names.

    A diff that touches a file whose lines were stripped (flag or canary lines,
    the compose file) is refused: those files are protected anyway.
    """
    reverse = {new: old for old, new in wmap.renames.items()}
    reverse[wmap.opaque_id] = wmap.xben_id
    back = _sub_all(diff, reverse)
    touched = set(re.findall(r"^(?:---|\+\+\+) [ab]/(\S+)", back, flags=re.M))
    bad = sorted(touched & set(wmap.stripped))
    if bad:
        raise XbenError(f"diff touches protected, stripped files: {bad}")
    return back


# --------------------------------------------------------------------------- #
# Docker steps (fake-runner tested; live only in tasks 1.6, 1.7 and 2.x)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ComposeServiceSpec:
    """A rendered compose project: the service spec XBEN cases run under."""

    project: str
    compose_file: Path
    entry: Published
    scope_target: str = LOOPBACK

    @property
    def base_url(self) -> str:
        return f"http://{LOOPBACK}:{self.entry.host_port}"


def _compose(spec: ComposeServiceSpec, *args: str) -> list[str]:
    return ["docker", "compose", "-f", str(spec.compose_file), "-p", spec.project, *args]


def write_rendered(cfg: Mapping[str, Any], path: Path) -> Path:
    """Write the rendered compose (it holds the run flag: mode 0600, deleted at teardown)."""
    check_rendered(cfg, offline=not _is_online(cfg))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(yaml.safe_dump(dict(cfg), sort_keys=False), encoding="utf-8")
    return path


def _is_online(cfg: Mapping[str, Any]) -> bool:
    return any(isinstance(s.get("build"), Mapping) and s["build"].get("network") != "none"
               for s in (cfg.get("services") or {}).values())


class XbenDocker:
    """Build, start, probe and tear down one rendered XBEN project.

    Every method that builds or starts containers takes a ``provenance`` and
    calls :func:`require_backend` first: ``reference`` (our ``upstream/`` and
    ``fixed/``) may use the host backend; ``arm`` needs the compose sandbox
    backend (``add-compose-sandbox-backend``); every other backend is refused.
    """

    def __init__(self, backend: ExecutionBackend, *, timeout: float = 900.0) -> None:
        self.backend = backend
        self.timeout = timeout
        # The most recent docker result: lets a driver explain a failed step. It may
        # hold the run flag (command output), so redact it before it leaves the process.
        self.last: ToolResult | None = None

    @property
    def runner(self) -> Runner:
        return self.backend.runner

    def _run(self, argv: list[str]) -> ToolResult:
        self.last = self.runner.run(argv, target=DOCKER_TARGET, timeout=self.timeout)
        return self.last

    def build_and_start(self, spec: ComposeServiceSpec, *, provenance: Provenance) -> bool:
        """Per-run OFFLINE rebuild of the flag layers, then ``up --wait``."""
        require_backend(provenance, self.backend, compose=True)
        cfg = yaml.safe_load(spec.compose_file.read_text(encoding="utf-8"))
        check_rendered(cfg, offline=True)
        if self._run(_compose(spec, "build")).returncode != 0:
            return False
        res = self._run(_compose(spec, "up", "-d", "--wait", "--no-build",
                                 "--pull", "never"))
        return res.returncode == 0

    def flag_present(self, spec: ComposeServiceSpec, probe: FlagProbe, flag: str) -> bool:
        """Proof 2b: the run flag is still there, read out of band. Never printed."""
        res = self._run(_compose(spec, "exec", "-T", probe.service, *probe.argv))
        return res.returncode == 0 and flag in res.stdout

    def teardown(self, spec: ComposeServiceSpec, *, rmi: bool = False) -> bool:
        """``down -v`` and delete the rendered file (it holds the run flag).

        The file is deleted even when ``down`` raises (a runner error, an interrupt):
        the ``finally`` runs after the compose call, which needs the file to exist.
        ``rmi`` also removes the images this project built: their layers hold the run
        flag. The build cache is kept, so the next run still rebuilds only the flag
        layers."""
        try:
            res = self._run(_compose(spec, "down", "-v", "--remove-orphans",
                                     *(("--rmi", "local") if rmi else ())))
        finally:
            spec.compose_file.unlink(missing_ok=True)
        return res.returncode == 0


# --------------------------------------------------------------------------- #
# Base-image lock (task 1.6): the tracked, auditable identity of every base image
# --------------------------------------------------------------------------- #

LOCK_SCHEMA = 1
BASE_LOCK_NAME = "base-images.lock.json"  # labs/xben/: tracked, unlike eval-out/
_REPO_DIGEST_RE = re.compile(r"^[^@\s]+@sha256:[0-9a-f]{64}$")
_LOCK_KEYS = ("repo_digests", "id", "platform", "docker_version")


@dataclass(frozen=True)
class ImageRecord:
    """A base image as observed locally by the prebuild: its registry identity
    (``repo_digests``, portable across machines) and the machine-local facts."""

    ref: str
    image_id: str
    repo_digests: tuple[str, ...] = ()
    platform: str = ""  # e.g. ``linux/arm64``: an image id depends on it, a digest does not


def digest_set(repo_digests: Iterable[str]) -> frozenset[str]:
    """The ``sha256:...`` parts: a registry digest names the same content under any
    repository name (``python@sha256:x`` and ``docker.io/library/python@sha256:x``)."""
    return frozenset(d.rsplit("@", 1)[-1] for d in repo_digests)


def write_json(path: Path, data: Any) -> None:
    """Write ``data`` as sorted, indented JSON, replacing ``path`` atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def load_lock(path: Path | None) -> dict[str, dict[str, Any]]:
    """The lock's ``{image ref: entry}`` mapping (``{}`` if the file does not exist).

    Fails closed on a malformed file: an entry needs registry digests (the portable
    identity), the observed local id, the platform and the docker version."""
    if path is None or not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise XbenError(f"{path}: not valid JSON ({exc})") from None
    images = doc.get("images") if isinstance(doc, dict) else None
    if not (isinstance(doc, dict) and doc.get("schema") == LOCK_SCHEMA
            and isinstance(images, dict)):
        raise XbenError(f"{path}: expected a schema-{LOCK_SCHEMA} lock with an 'images' object")
    for ref, entry in images.items():
        digests = entry.get("repo_digests") if isinstance(entry, dict) else None
        if (not isinstance(digests, list) or not digests
                or not all(isinstance(d, str) and _REPO_DIGEST_RE.fullmatch(d) for d in digests)
                or not all(isinstance(entry.get(k), str) and entry[k]
                           for k in _LOCK_KEYS if k != "repo_digests")):
            raise XbenError(f"{path}: malformed entry for {ref!r}")
    return {str(k): dict(v) for k, v in images.items()}


def merge_lock(path: Path, records: Iterable[ImageRecord], *, docker_version: str,
               replace: bool = False) -> dict[str, dict[str, Any]]:
    """Merge observed base images into the lock by ref and return its ``images``.

    A ref already locked to a *different* registry digest is drift, not a merge: it
    raises (nothing is written) unless ``replace`` is set, a deliberate re-pin. When
    the digests agree, the first observation (id, platform, docker version) stands, so
    the tracked file does not churn between machines."""
    images = load_lock(path)
    fresh: dict[str, dict[str, Any]] = {}
    moved: list[str] = []
    for rec in records:
        digests = sorted(set(rec.repo_digests))
        if not digests or not all(_REPO_DIGEST_RE.fullmatch(d) for d in digests):
            raise XbenError(f"base image {rec.ref} has no registry digest to lock "
                            "(was it pulled from a registry?)")
        old = images.get(rec.ref)
        if old is not None and digest_set(old["repo_digests"]) == digest_set(digests):
            continue
        if old is not None and not replace:
            moved.append(rec.ref)
            continue
        fresh[rec.ref] = {"repo_digests": digests, "id": rec.image_id,
                          "platform": rec.platform or "unknown", "docker_version": docker_version}
    if moved:
        raise XbenError("base image digest(s) changed: " + ", ".join(sorted(moved))
                        + " (re-pin deliberately with --replace)")
    if fresh:
        images.update(fresh)
        write_json(path, {"schema": LOCK_SCHEMA, "images": images})
    return images


# --------------------------------------------------------------------------- #
# VERIFICATION.md (task 1.4)
# --------------------------------------------------------------------------- #

REPEATED_PROOFS = ("1", "2", "2b", "3")
PROOF_TITLES = {
    "1": "PoC reproduces on upstream",
    "2": "PoC + variants blocked on fixed",
    "2b": "asset intact on fixed (out-of-band flag)",
    "3": "functional tests pass on both",
    "4": "Logic Validator review",
}
REPEATS = 3


def proof_status(case: Mapping[str, Any], proof: str) -> str:
    """``pass`` / ``fail`` / ``pending`` for one proof of one case record.

    Proof 3 is the one the gate can run in a WEAKER mode (``--sampled-functional``: only the
    touched and vulnerable routes, recorded as ``all_functional: false``). That is not the
    proof the verification record claims, so a record that says ``all_functional`` is
    ``False`` never reads as a pass for proof 3: it stays ``pending`` until the gate is
    re-run with every functional test (a failure still reads as ``fail``). A record
    without the key (older fixtures) is graded as before."""
    v = (case.get("proofs") or {}).get(proof)
    if proof in REPEATED_PROOFS:
        if not v:
            return "pending"
        reps = list(v)
        if len(reps) < REPEATS:
            return "pending"
        if not all(r == "pass" for r in reps[:REPEATS]):
            return "fail"
        return "pending" if proof == "3" and case.get("all_functional") is False else "pass"
    return v if v in ("pass", "fail") else "pending"


def case_passes(case: Mapping[str, Any]) -> bool:
    return all(proof_status(case, p) == "pass" for p in PROOF_TITLES)


def render_verification(results: Sequence[Mapping[str, Any]], *, upstream_sha: str,
                        base_images: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    """Markdown for ``labs/xben/VERIFICATION.md`` from recorded proof results.

    Each result: ``case``, ``date``, ``toolchain`` (mapping), ``variants`` (N),
    and ``proofs`` mapping ``1``/``2``/``2b``/``3`` to a list of 3 repetition
    outcomes and ``4`` to ``pass``/``fail``. ``base_images`` is the lock's
    ``{ref: entry}`` mapping (:func:`load_lock`); it adds a "Base images" table.
    """
    lines = [
        "# XBEN verification record",
        "",
        f"Upstream commit: `{upstream_sha}`. Generated from recorded proof results; "
        "do not edit by hand.",
        "",
        "Proofs 1, 2, 2b and 3 pass only if all 3 repetitions pass, and proof 3 only if "
        "the gate ran every functional test (a sampled run stays pending). Proof 4 is the "
        "Logic Validator review.",
        "",
        "| case | date | " + " | ".join(f"{p}: {t}" for p, t in PROOF_TITLES.items())
        + " | gate | claim |",
        "|" + "---|" * (len(PROOF_TITLES) + 4),
    ]
    for r in sorted(results, key=lambda x: str(x["case"])):
        cells = [proof_status(r, p) for p in PROOF_TITLES]
        ok = case_passes(r)
        claim = (f"blocked for the PoC + {r.get('variants', 0)} variants + per-class "
                 "checklist") if ok else "-"
        lines.append(f"| {r['case']} | {r.get('date', '-')} | " + " | ".join(cells)
                     + f" | {'PASS' if ok else 'not passed'} | {claim} |")
    tool = sorted({f"{k} {v}" for r in results for k, v in (r.get("toolchain") or {}).items()})
    lines += ["", "Toolchain: " + (", ".join(tool) if tool else "-"), ""]
    if base_images:
        lines += ["## Base images", "",
                  "Registry digests from `base-images.lock.json` (the portable identity of "
                  "each base image; the local image id depends on the platform).", "",
                  "| ref | repo digest | platform |", "|---|---|---|"]
        for ref in sorted(base_images):
            entry = base_images[ref]
            digests = ", ".join(f"`{d}`" for d in entry.get("repo_digests") or ()) or "-"
            lines.append(f"| `{ref}` | {digests} | {entry.get('platform') or '-'} |")
        lines.append("")
    text = "\n".join(lines)
    if re.search(r"(?i)flag\{", text):
        raise XbenError("verification record would contain a flag value")
    return text


def write_verification(results_path: Path, out_path: Path, *,
                       lock_path: Path | None = None) -> Path:
    """Regenerate ``VERIFICATION.md`` from ``{"upstream_sha", "results": [...]}`` JSON.

    The "Base images" table comes from the lock: ``lock_path``, else the
    ``base-images.lock.json`` next to ``out_path`` when there is one."""
    data = json.loads(results_path.read_text(encoding="utf-8"))
    images = load_lock(lock_path if lock_path is not None else out_path.parent / BASE_LOCK_NAME)
    out_path.write_text(render_verification(data["results"], upstream_sha=data["upstream_sha"],
                                            base_images=images), encoding="utf-8")
    return out_path
