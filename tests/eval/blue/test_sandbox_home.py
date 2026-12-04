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
    assert env["DOTNET_CLI_HOME"] == "/tmp"
    assert env["DOTNET_CLI_TELEMETRY_OPTOUT"] == "1"  # no telemetry call, so no egress attempt
    # .NET named mutexes (NuGet-Migrations) live under XDG_RUNTIME_DIR, else under the passwd home
    # (read-only /root, or no entry at all for the host uid): the tmpfs fixes it, no new mount
    assert env["XDG_RUNTIME_DIR"] == "/tmp"
    assert env["DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK"] == "1"
    # NUGET_PACKAGES is not set here (v2 task 0.6): it is the image's own offline cache
    assert all(v.startswith("/tmp") or v in ("1", "false") for v in env.values())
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


# --- v2 task 0.6: the sandbox must not hide an image's baked offline NuGet cache ---------------

NUGET_KEYS = ("NUGET_PACKAGES", "NUGET_HTTP_CACHE_PATH", "NUGET_FALLBACK_PACKAGES",
              "NUGET_PLUGINS_CACHE_PATH", "RestoreSources", "RestorePackagesPath",
              "RestoreFallbackFolders", "RestoreAdditionalProjectSources",
              "RestoreAdditionalProjectFallbackFolders")


def test_sandbox_env_does_not_shadow_the_baked_nuget_cache(tmp_path: Path) -> None:
    """A dotnet image declares its OFFLINE package cache with ``NUGET_PACKAGES`` (the dotnet8
    image: /opt/nuget/packages; a case family's own image fills it). Setting that variable here
    pointed restore at an empty /tmp folder and failed every restore with NU1301 in 12 to 23 s
    (found after REAL-JR). The harness leaves every NuGet location to the image."""
    assert not [k for k in SANDBOX_ENV if k.upper() in {n.upper() for n in NUGET_KEYS}]
    assert not any(".nuget" in v or "nuget" in v.lower() for v in SANDBOX_ENV.values())
    env = _env(container_run_argv("docker", _spec(tmp_path), "n"))
    assert not [k for k in env if k.upper() in {n.upper() for n in NUGET_KEYS}]


def test_the_image_value_reaches_the_container_and_a_case_can_still_set_one(
        tmp_path: Path) -> None:
    """No ``--env NUGET_PACKAGES`` means docker keeps the image's ENV; a case that really needs a
    different location sets it through ``SandboxSpec.env`` (a per-case choice, not a global one)."""
    plain = container_run_argv("docker", _spec(tmp_path / "a"), "n")
    assert not any(a.startswith("NUGET_PACKAGES=") for a in plain)
    case = _env(container_run_argv(
        "docker", _spec(tmp_path / "b", env={"NUGET_PACKAGES": "/opt/other"}), "n"))
    assert case["NUGET_PACKAGES"] == "/opt/other"


TOOLCHAIN_HYGIENE = {"MSBUILDDISABLENODEREUSE": "1", "UseSharedCompilation": "false"}


def test_the_environment_stays_case_agnostic() -> None:
    """Per-case build switches (a project's own MSBuild property, a case's own feed) live in
    that case's image or ``SandboxSpec.env``; the global default carries no
    MSBuild property except the two toolchain-hygiene settings below, which are about the
    container's memory and not about any project."""
    msbuild_like = {k for k in SANDBOX_ENV if k.lower().startswith(("skip", "msbuild", "restore"))
                    or k in TOOLCHAIN_HYGIENE}
    assert msbuild_like - {"DOTNET_SKIP_FIRST_TIME_EXPERIENCE",
                           "DOTNET_SKIP_WORKLOAD_INTEGRITY_CHECK"} == set(TOOLCHAIN_HYGIENE)
    assert not any(k.lower().startswith("skip") and "dotnet" not in k.lower()
                   for k in SANDBOX_ENV)  # no per-project "skip a build step" switch


def test_no_resident_build_servers_are_left_in_the_two_gib_container(tmp_path: Path) -> None:
    """Resident MSBuild nodes and the Roslyn server accumulated over repeated builds in the 2 GiB
    arm container until builds hung (v2 task 0.6): every arm's environment turns both off."""
    env = _env(container_run_argv("docker", _spec(tmp_path), "n"))
    assert {k: env[k] for k in TOOLCHAIN_HYGIENE} == TOOLCHAIN_HYGIENE


def test_the_dotnet_image_still_declares_the_offline_cache() -> None:
    """The other half of the contract: the cache location is the image's ``ENV``, mounted
    read-only at run time, so removing the override here leaves restore pointing at it."""
    dockerfile = (Path(__file__).resolve().parents[3] / "labs" / "blue" / "sandbox"
                  / "dotnet8.Dockerfile").read_text(encoding="utf-8")
    assert "NUGET_PACKAGES=/opt/nuget/packages" in dockerfile
    assert "mkdir -p /opt/nuget/packages" in dockerfile
