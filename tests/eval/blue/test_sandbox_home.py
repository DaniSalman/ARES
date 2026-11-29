# ruff: noqa: S108  (the container tmpfs path, not a host temp file)
"""The writable, ephemeral sandbox HOME (v2 task 0.5): a harness-level environment fix applied
to every arm identically. No Docker: the container arguments are checked as built."""

from __future__ import annotations

from pathlib import Path

from ares.eval.blue.protocol import ProtectedPath
from ares.eval.blue.sandbox import SANDBOX_ENV, SandboxSpec, container_run_argv


def _env(argv: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for i, a in enumerate(argv):
        if a == "--env":
            k, _, v = argv[i + 1].partition("=")
            out[k] = v
    return out


def _spec(tmp: Path, **kw: object) -> SandboxSpec:
    ws = tmp / "ws"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "tests").mkdir(exist_ok=True)
    (ws / "tests" / "t.py").write_text("x\n")
    return SandboxSpec(image="img:1", workspace=ws, **kw)  # type: ignore[arg-type]


def test_every_sandbox_gets_a_writable_ephemeral_home_on_the_container_tmpfs(
        tmp_path: Path) -> None:
    argv = container_run_argv("docker", _spec(tmp_path), "n")
    env = _env(argv)
    assert env["HOME"] == "/tmp" and env["TMPDIR"] == "/tmp"  # the tmpfs, gone with the container
    assert env["DOTNET_CLI_HOME"] == "/tmp" and env["NUGET_PACKAGES"] == "/tmp/.nuget/packages"
    assert env["DOTNET_CLI_TELEMETRY_OPTOUT"] == "1"  # no telemetry call, so no egress attempt
    # .NET named mutexes (NuGet-Migrations) live under XDG_RUNTIME_DIR, else under the passwd home
    # (read-only /root, or no entry at all for the host uid): the tmpfs fixes it, no new mount
    assert env["XDG_RUNTIME_DIR"] == "/tmp"
    assert env["DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK"] == "1"
    assert all(v.startswith("/tmp") or v == "1" for v in env.values())
    assert "--tmpfs" in argv and argv[argv.index("--tmpfs") + 1].startswith("/tmp:rw")


def test_the_fix_changes_neither_the_network_nor_the_protected_mounts(tmp_path: Path) -> None:
    spec = _spec(tmp_path, protected=(ProtectedPath(path="tests"),))
    argv = container_run_argv("docker", spec, "n")
    assert argv[argv.index("--network") + 1] == "none" and "--read-only" in argv
    assert any(a.endswith(":/workspace/tests:ro") for a in argv)  # still mounted read-only
    assert "--cap-drop" in argv and "no-new-privileges" in argv
    assert all(not a.startswith("--network=") for a in argv)
    # nothing outside /tmp became writable: only the workspace volume is rw
    assert [a for a in argv if a.endswith(":rw") and a != "/tmp:rw,nosuid,nodev"
            and "/workspace" not in a] == []


def test_the_environment_is_the_same_for_every_arm(tmp_path: Path) -> None:
    """The argument builder has no arm parameter: two arms' sandboxes (and the ranker's) get
    byte-identical environment arguments for the same task."""
    a = _env(container_run_argv("docker", _spec(tmp_path / "a"), "arm-1"))
    b = _env(container_run_argv("docker", _spec(tmp_path / "b"), "arm-2"))
    assert a == b == SANDBOX_ENV


def test_an_explicit_spec_env_overrides_a_default(tmp_path: Path) -> None:
    env = _env(container_run_argv(
        "docker", _spec(tmp_path, env={"HOME": "/tmp/custom", "EXTRA": "1"}), "n"))
    assert env["HOME"] == "/tmp/custom" and env["EXTRA"] == "1" and env["TMPDIR"] == "/tmp"


def test_the_default_environment_holds_nothing_secret_or_networked() -> None:
    blob = " ".join(f"{k}={v}" for k, v in SANDBOX_ENV.items()).lower()
    for word in ("key", "token", "secret", "password", "proxy", "http"):
        assert word not in blob


def test_dotnet_needs_no_new_writable_mount(tmp_path: Path) -> None:
    """v2 task 0.5b: the read-only root is kept and the only tmpfs is /tmp (the named-mutex
    files go there through XDG_RUNTIME_DIR), so nothing dotnet needs widens the writable set."""
    argv = container_run_argv("docker", _spec(tmp_path), "n")
    tmpfs = [argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"]
    assert len(tmpfs) == 1 and tmpfs[0].startswith("/tmp:rw")
    assert "--read-only" in argv
    assert not any("/root" in a or "/usr/share/dotnet" in a for a in argv)
