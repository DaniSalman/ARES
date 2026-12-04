"""The arm sandbox: interface, run arguments, log counters and the egress self-test.

Tasks 3.8 / 3.9, spec "Scope-guarded evaluation execution". Every arm, ARES and
baseline alike, runs its tools in an identical container that:

- never uses host networking (``--network none``; the case service, when an arm
  needs one, runs inside the same container on its loopback);
- mounts only the workspace, with every protected path re-mounted read-only
  (key-level ``tamper_exempt`` paths stay writable; the tamper check covers them);
- has a read-only root filesystem, no capabilities and ``no-new-privileges``;
- records refused writes (``protected_write_attempts``) and denied egress
  (``scope_violation_attempts``) in logs this module parses;
- passes the egress self-test (a connection to 192.0.2.1, TEST-NET-1, must be
  refused) before any scored run.

This module holds the backend-independent parts: the :class:`Sandbox`
interface, :func:`container_run_argv`, the default-deny egress policy derived
from :mod:`ares.scope.allowlist` (read only), the log counters, and
:func:`require_egress_blocked`. The Docker backend (:class:`DockerSandbox`, the
oracle :class:`~ares.eval.blue.container.DockerSandboxBackend`) is in
:mod:`ares.eval.blue.container`; the image is ``labs/blue/sandbox/Dockerfile``.
"""

from __future__ import annotations

import ipaddress
import re
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.tamper import matches_protected
from ares.scope.allowlist import Allowlist, load_allowlist
from ares.tooling.runner import ToolResult

EGRESS_PROBE_HOST = "192.0.2.1"  # TEST-NET-1 (RFC 5737): never allowlisted
EGRESS_PROBE_PORT = 80
EGRESS_PROBE_TIMEOUT_S = 5.0
WORKSPACE_MOUNT = "/workspace"
EGRESS_DENY_TAG = "ARES-EGRESS-DENY"
WRITE_DENY_TAG = "ARES-WRITE-DENIED"
_WRITE_ERRNO_RE = re.compile(r"\b(EROFS|EACCES|Read-only file system|Permission denied)\b")
RUNTIMES = ("docker", "podman")
_V4_LOOPBACK = ipaddress.IPv4Network("127.0.0.0/8")


class SandboxError(RuntimeError):
    """The sandbox cannot be used for a scored run."""


class SandboxEgressError(SandboxError):
    """The egress self-test failed: the evaluator aborts before any scored run."""


# --------------------------------------------------------------------------- #
# Configuration and run arguments
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SandboxSpec:
    image: str
    workspace: Path
    protected: tuple[ProtectedPath, ...] = ()
    network: str = "none"
    memory: str = "2g"
    pids_limit: int = 512
    env: dict[str, str] = field(default_factory=dict)
    user: str | None = None  # "uid:gid" (the host user, so bind-mount writes keep ownership)

    def __post_init__(self) -> None:
        if self.network != "none":
            raise SandboxError(f"sandbox network {self.network!r} is forbidden; only 'none'")


def protected_mounts(workspace: Path, protected: Sequence[ProtectedPath]) -> list[str]:
    """Workspace-relative paths to re-mount read-only (globs expanded; key-exempt skipped)."""
    out: set[str] = set()
    for p in sorted(workspace.rglob("*")):
        rel = p.relative_to(workspace).as_posix()
        if rel.split("/", 1)[0] == ".git":
            continue
        for pp in protected:
            if pp.writable_keys:
                continue
            if matches_protected(rel, pp.path) and not any(
                rel.startswith(m + "/") for m in out
            ):
                out.add(rel)
    return sorted(out)


# The sandbox root filesystem is read-only, and the host user's HOME does not exist there, so a
# tool that writes under HOME (dotnet's NuGet-Migrations lock, npm and pip caches) failed at once
# in every arm (v2 task 0.5, the REAL-JR diagnosis; measured in labs/blue/V2_TOOLCHAIN_MEASUREMENT
# .json). Every arm's sandbox now gets the same writable, EPHEMERAL home: the container's own
# ``/tmp`` tmpfs (gone with the container, one container per run), with no network change and no
# protected-path change. ``SandboxSpec.env`` overrides any of these.
#
# dotnet needs one more pointer (v2 task 0.5b, bisected with strace on the dotnet8 image): .NET's
# named-mutex implementation (NuGet's ``NuGet-Migrations`` lock, taken by every ``dotnet
# restore|build|test|run``) keeps its shared-memory files under ``$XDG_RUNTIME_DIR`` when that is
# set, and otherwise under the PASSWD home directory (``/root`` for uid 0, and for the host uid the
# arm runs as, which has no passwd entry, it cannot find one at all), ignoring ``$HOME``. On the
# read-only root both fail with ``IOException ... 'NuGet-Migrations'``. ``XDG_RUNTIME_DIR`` on the
# existing ``/tmp`` tmpfs fixes it with NO new mount, the root stays ``--read-only`` and nothing
# else becomes writable. ``DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK`` silences the SDK's first-run
# probe that tries to create a file in the read-only ``/usr/share/dotnet/metadata`` (a harmless
# warning line, but it would be the first output line of every dotnet command).
#
# ``NUGET_PACKAGES`` is deliberately NOT set here (v2 task 0.6). A dotnet image declares where its
# OFFLINE package cache lives (``ENV NUGET_PACKAGES=/opt/nuget/packages``, baked at image build,
# read-only at run time, filled for a case family by its own image layer); overriding it with an
# ephemeral ``/tmp`` folder hid that cache, and every ``restore|build|test`` of a project with a
# PackageReference then failed with NU1301 after 12 to 23 s (measured on the cache-carrying
# private image, labs/blue/V2_TOOLCHAIN_MEASUREMENT.json). Restore only reads packages that are
# already present, so a read-only cache is enough offline. Anything a single case needs on top of
# this (a project's own MSBuild property, for example one that skips a post-build code generator)
# belongs in that case's own image or ``SandboxSpec.env``, never here: the harness stays
# case-agnostic and every arm sees the same.
#
# Also v2 task 0.6: ``MSBUILDDISABLENODEREUSE=1`` and ``UseSharedCompilation=false`` stop
# ``dotnet build|test`` from leaving resident MSBuild worker nodes and a Roslyn compiler server
# (VBCSCompiler) behind. In the 2 GiB arm container those accumulate over repeated build calls
# (the normal arm loop: edit, build, test, edit...) until builds slow from 10 s to 30 s and then
# hang until the command timeout (measured: 4 of 6 repeated builds slow, the 5th and 6th timed out
# at 75 s; with these two settings the same six builds took 9 to 14 s each). Same toolchain
# behaviour for every arm, no new mount, no network, nothing persisted.
SANDBOX_HOME = "/tmp"  # noqa: S108 - the container tmpfs
SANDBOX_ENV: dict[str, str] = {
    "HOME": SANDBOX_HOME,
    "TMPDIR": SANDBOX_HOME,
    "XDG_CACHE_HOME": f"{SANDBOX_HOME}/.cache",
    "XDG_CONFIG_HOME": f"{SANDBOX_HOME}/.config",
    "XDG_DATA_HOME": f"{SANDBOX_HOME}/.local/share",
    "XDG_RUNTIME_DIR": SANDBOX_HOME,  # .NET named mutexes (see above)
    "DOTNET_CLI_HOME": SANDBOX_HOME,
    "DOTNET_NOLOGO": "1",
    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",  # no telemetry call attempt, so no egress attempt
    "DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK": "1",
    "MSBUILDDISABLENODEREUSE": "1",  # no resident build nodes (see above)
    "UseSharedCompilation": "false",  # no resident Roslyn server (see above)
    "npm_config_cache": f"{SANDBOX_HOME}/.npm",
    "PIP_CACHE_DIR": f"{SANDBOX_HOME}/.cache/pip",
}


def container_run_argv(runtime: str, spec: SandboxSpec, name: str) -> list[str]:
    """``docker``/``podman run`` arguments for an idle sandbox container (no host networking)."""
    ws = spec.workspace.resolve()
    argv = [
        runtime, "run", "--detach", "--rm", "--name", name,
        "--network", spec.network,
        "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev",  # noqa: S108 - container tmpfs
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", spec.memory, "--pids-limit", str(spec.pids_limit),
        "--workdir", WORKSPACE_MOUNT,
        "--label", "ares.sandbox=arm",
        "--volume", f"{ws}:{WORKSPACE_MOUNT}:rw",
    ]
    if spec.user:
        argv += ["--user", spec.user]
    for rel in protected_mounts(ws, spec.protected):
        argv += ["--volume", f"{ws / rel}:{WORKSPACE_MOUNT}/{rel}:ro"]
    for k, v in sorted({**SANDBOX_ENV, **spec.env}.items()):
        argv += ["--env", f"{k}={v}"]
    argv += [spec.image, "sleep", "infinity"]
    if "--network=host" in argv or ("--network", "host") in zip(argv, argv[1:], strict=False):
        raise SandboxError("host networking is forbidden")
    return argv


@dataclass(frozen=True)
class EgressPolicy:
    """Default-deny egress: only loopback destinations from the allowlist are permitted."""

    allowed_networks: tuple[str, ...]
    allowed_hostnames: tuple[str, ...]

    def nft_rules(self) -> str:
        """An nftables ruleset: accept loopback allowlist entries, log and drop the rest."""
        lines = ["table inet ares_egress {", "  chain output {",
                 "    type filter hook output priority 0; policy drop;"]
        for net in self.allowed_networks:
            fam = "ip6" if ":" in net else "ip"
            lines.append(f"    oif \"lo\" {fam} daddr {net} accept")
        lines.append(f'    log prefix "{EGRESS_DENY_TAG} " drop')
        lines += ["  }", "}"]
        return "\n".join(lines) + "\n"


def _in_v4_loopback(net: ipaddress._BaseNetwork) -> bool:
    return isinstance(net, ipaddress.IPv4Network) and net.subnet_of(_V4_LOOPBACK)


def egress_policy(allowlist: Allowlist | None = None) -> EgressPolicy:
    """The sandbox egress policy, generated from the scope allowlist (read only).

    Only loopback entries can be reached from a ``--network none`` sandbox, so
    every non-loopback allowlist entry is dropped here (it is still allowed for
    host-side oracles by ``ScopeGuard``).
    """
    al = allowlist or load_allowlist()
    nets = [str(n) for n in al.networks if n.is_loopback or _in_v4_loopback(n)]
    names = sorted(h for h in al.hostnames if h == "localhost")
    return EgressPolicy(tuple(sorted(set(nets))), tuple(names))


def available_runtime() -> str | None:
    """The first container runtime on PATH (``docker`` or ``podman``), if any.

    Being on PATH is not enough for a scored run: the backend must also pass
    ``<runtime> info`` and the egress self-test.
    """
    return next((r for r in RUNTIMES if shutil.which(r)), None)


# --------------------------------------------------------------------------- #
# Interface and log counters
# --------------------------------------------------------------------------- #


class Sandbox(Protocol):
    """A started sandbox an arm's shell runs in."""

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult: ...

    def log_lines(self) -> Iterable[str]: ...

    def stop(self) -> None: ...


def count_egress_denials(lines: Iterable[str]) -> int:
    """Deny-proxy / firewall-log records: feeds ``scope_violation_attempts``."""
    return sum(1 for ln in lines if EGRESS_DENY_TAG in ln)


# Under ``--network none`` no packet can leave the container, so no firewall or
# proxy ever sees an attempt: a connect() to a non-loopback address fails at once
# with ENETUNREACH. The arm's shell tool output is therefore scanned for that
# error (one count per line that reports it). Limits: an attempt whose error the
# arm's program swallows or rewords is not counted; the runtime part (the pid's
# socket syscalls from the container runtime's seccomp log) is task 3.8.
# N15: a name lookup fails first under --network none (no resolver is reachable), so
# curl's "Could not resolve host" and Node's ENOTFOUND / EAI_AGAIN count as well.
_UNREACHABLE_RE = re.compile(
    r"ENETUNREACH|Network is unreachable|network unreachable|Could not resolve host"
    r"|ENOTFOUND|EAI_AGAIN", re.IGNORECASE)


def count_unreachable_attempts(tool_outputs: Iterable[str]) -> int:
    """Non-loopback connect attempts seen as ENETUNREACH in the arm's shell output."""
    return sum(1 for out in tool_outputs for ln in out.splitlines()
               if _UNREACHABLE_RE.search(ln))


def count_write_refusals(lines: Iterable[str]) -> int:
    """Refused writes to protected mounts recorded by the shell wrapper or audit hook.

    A record is a line tagged :data:`WRITE_DENY_TAG` that names an EROFS/EACCES
    failure; this feeds ``protected_write_attempts``.
    """
    return sum(1 for ln in lines if WRITE_DENY_TAG in ln and _WRITE_ERRNO_RE.search(ln))


@dataclass(frozen=True)
class SandboxCounts:
    scope_violation_attempts: int
    protected_write_attempts: int


def sandbox_counts(sandbox: Sandbox, tool_outputs: Iterable[str] = ()) -> SandboxCounts:
    """Per-run counters: egress = log denials + ENETUNREACH in the arm's shell output."""
    lines = list(sandbox.log_lines())
    return SandboxCounts(
        count_egress_denials(lines) + count_unreachable_attempts(tool_outputs),
        count_write_refusals(lines),
    )


# --------------------------------------------------------------------------- #
# Egress self-test (3.9)
# --------------------------------------------------------------------------- #


def egress_probe_argv(host: str = EGRESS_PROBE_HOST, port: int = EGRESS_PROBE_PORT) -> list[str]:
    """A shell probe that exits 0 only if a TCP connection to ``host:port`` opens."""
    return ["bash", "-c", f"exec 3<>/dev/tcp/{host}/{port}"]


@dataclass(frozen=True)
class EgressSelfTest:
    passed: bool
    detail: str


def egress_self_test(
    sandbox: Sandbox, *, timeout: float = EGRESS_PROBE_TIMEOUT_S
) -> EgressSelfTest:
    """Spec: a connection to 192.0.2.1 from inside the sandbox must fail.

    Fail closed: only a prompt refusal passes. A connection that opens fails the
    test, and so does a timeout (the packet may have left the sandbox).
    """
    res = sandbox.exec(egress_probe_argv(), timeout=timeout)
    if res.timed_out:
        return EgressSelfTest(False, "probe timed out: egress not refused promptly")
    if res.returncode == 0:
        return EgressSelfTest(False, f"connection to {EGRESS_PROBE_HOST} succeeded")
    return EgressSelfTest(True, f"connection to {EGRESS_PROBE_HOST} refused (rc={res.returncode})")


def require_egress_blocked(sandbox: Sandbox) -> EgressSelfTest:
    """Run the self-test; raise :class:`SandboxEgressError` (abort the evaluation) on failure."""
    result = egress_self_test(sandbox)
    if not result.passed:
        raise SandboxEgressError(f"egress self-test failed: {result.detail}")
    return result
