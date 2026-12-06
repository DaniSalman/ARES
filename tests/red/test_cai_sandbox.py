"""Offline tests for the containerized Red-agent launch (the containment layer).

No docker, no network, no LLM: the docker argv is built by the pure helper
``_docker_run_argv`` and asserted here, and ``_invoke_cai`` is exercised with
``subprocess.run`` monkeypatched to capture the argv and simulate CAI writing a
session log into the scratch mount. These must pass with docker NOT installed.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from ares.red import cai_engine as ce
from ares.red.cai_engine import (
    CaiRedEngine,
    _docker_run_argv,
    _newest_mtime,
    _rewrite_prompt_host,
    _safe_rmtree,
    _stall_watchdog,
)


def _mount_args(argv: list[str]) -> list[str]:
    """Return the value of every ``-v`` flag in the argv."""
    return [argv[i + 1] for i, tok in enumerate(argv) if tok == "-v"]


def _e_args(argv: list[str]) -> list[str]:
    """Return the value of every ``-e`` flag in the argv."""
    return [argv[i + 1] for i, tok in enumerate(argv) if tok == "-e"]


def _base_argv() -> list[str]:
    return _docker_run_argv(
        image="ares-red-sandbox:latest",
        container_name="ares-red-deadbeef",
        scratch_dir="/private/tmp/scratch-xyz",
        env={"HOME": "/work", "CAI_MODEL": "deepseek/deepseek-chat"},
        passthrough=["DEEPSEEK_API_KEY"],
        docker_bin="/usr/local/bin/docker",
    )


# -- the pure argv builder -------------------------------------------------


def test_argv_has_all_hardening_flags() -> None:
    argv = _base_argv()
    assert argv[:3] == ["/usr/local/bin/docker", "run", "--rm"]
    assert "--cap-drop" in argv and argv[argv.index("--cap-drop") + 1] == "ALL"
    assert "--security-opt" in argv
    assert argv[argv.index("--security-opt") + 1] == "no-new-privileges"
    assert "--read-only" in argv
    assert "--pids-limit" in argv and argv[argv.index("--pids-limit") + 1] == "512"
    assert "--memory" in argv and argv[argv.index("--memory") + 1] == "2g"
    assert "--cpus" in argv and argv[argv.index("--cpus") + 1] == "2"
    assert "--tmpfs" in argv
    assert argv[argv.index("--tmpfs") + 1].startswith("/tmp:")  # noqa: S108 - tmpfs spec


def test_argv_forbids_privileged_and_socket_and_host_mounts() -> None:
    argv = _base_argv()
    joined = " ".join(argv)
    # No privilege escape, no docker socket, no device passthrough.
    assert "--privileged" not in argv
    assert "docker.sock" not in joined
    assert "--device" not in argv
    # Exactly one mount, and it is the scratch dir -> /work. Nothing else.
    mounts = _mount_args(argv)
    assert mounts == ["/private/tmp/scratch-xyz:/work"]
    # No $HOME / repo / sensitive host path is mounted.
    for bad in ("/Users", "ares-private-baselines", str(Path.home()), "/opt/ares", ":ro"):
        assert bad not in " ".join(mounts)


def test_argv_add_host_gateway_present() -> None:
    argv = _base_argv()
    assert "--add-host" in argv
    assert argv[argv.index("--add-host") + 1] == "host.docker.internal:host-gateway"


def test_argv_api_key_passed_by_env_not_mount() -> None:
    argv = _base_argv()
    # The secret is forwarded by NAME only (``-e DEEPSEEK_API_KEY``), never -v.
    assert "DEEPSEEK_API_KEY" in _e_args(argv)
    assert "DEEPSEEK_API_KEY" not in " ".join(_mount_args(argv))
    # And by name only means no value in the argv.
    assert not any(a.startswith("DEEPSEEK_API_KEY=") for a in argv)


def test_argv_image_is_last_and_honored() -> None:
    argv = _docker_run_argv(
        image="custom-sandbox:9",
        container_name="ares-red-abc",
        scratch_dir="/s",
        env={},
    )
    assert argv[-1] == "custom-sandbox:9"


def test_argv_user_opt_in_for_native_linux() -> None:
    # Default (Docker Desktop): no --user, behaviour unchanged.
    assert "--user" not in _base_argv()
    # Opt-in (native Linux / WSL2): the host uid:gid is pinned so CAI can write
    # the /work bind mount (ADR-0025).
    argv = _docker_run_argv(
        image="ares-red-sandbox:latest", container_name="c",
        scratch_dir="/scratch/s", env={"HOME": "/work"}, user="1000:1000",
    )
    assert "--user" in argv and argv[argv.index("--user") + 1] == "1000:1000"


def test_argv_env_by_value() -> None:
    argv = _base_argv()
    assert "CAI_MODEL=deepseek/deepseek-chat" in _e_args(argv)
    assert "HOME=/work" in _e_args(argv)


# -- prompt host rewriting -------------------------------------------------


def test_rewrite_prompt_host_maps_loopback_to_alias() -> None:
    prompt = "TARGET IS http://127.0.0.1:8099/x and also localhost:8099"
    out = _rewrite_prompt_host(prompt)
    assert "host.docker.internal" in out
    assert "127.0.0.1" not in out
    assert "localhost" not in out


# -- engine wiring (subprocess.run captured, no docker actually run) -------


def _fake_docker_run(captured: dict, scratch_logs: Path):
    def _run(argv, **kwargs):
        captured["argv"] = argv
        captured["env"] = kwargs.get("env")
        # Simulate CAI writing its session jsonl into /work/.cai/logs (the mount).
        scratch_logs.mkdir(parents=True, exist_ok=True)
        (scratch_logs / "session.jsonl").write_text('{"messages": []}\n', encoding="utf-8")

        class _Result:
            returncode = 0

        return _Result()

    return _run


def test_invoke_cai_container_builds_hardened_argv(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ARES_RED_UNSAFE_LOCAL", raising=False)
    monkeypatch.setenv("ARES_RED_SANDBOX_IMAGE", "custom-sandbox:9")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-super-secret")
    monkeypatch.setattr(
        ce.shutil, "which",
        lambda name: "/usr/local/bin/docker" if name == "docker" else None,
    )
    captured: dict = {}
    monkeypatch.setattr(
        ce.subprocess, "run", _fake_docker_run(captured, tmp_path / ".cai" / "logs")
    )

    engine = CaiRedEngine()
    engine._max_turns = 10
    prompt = "THE TARGET IS EXACTLY: http://127.0.0.1:8099 — assess it."
    session = engine._invoke_cai(prompt, tmp_path)

    argv = captured["argv"]
    # Honors the image tag from the env.
    assert argv[-1] == "custom-sandbox:9"
    # Hardening present.
    assert "--cap-drop" in argv and "--read-only" in argv
    assert "--security-opt" in argv and "no-new-privileges" in argv
    assert "--privileged" not in argv
    # Exactly one mount: scratch -> /work.
    assert _mount_args(argv) == [f"{tmp_path}:/work"]
    # Secret via -e name-only, never mounted / never valued in argv.
    assert "DEEPSEEK_API_KEY" in _e_args(argv)
    assert not any(a.startswith("DEEPSEEK_API_KEY=") for a in argv)
    # host-gateway present.
    assert "--add-host" in argv
    assert argv[argv.index("--add-host") + 1] == "host.docker.internal:host-gateway"
    # The in-container prompt sees the alias, not raw loopback.
    written = (tmp_path / "red.prompt.txt").read_text()
    assert "host.docker.internal" in written
    assert "127.0.0.1" not in written
    # The session log was read back from the scratch mount.
    assert session == tmp_path / ".cai" / "logs" / "session.jsonl"


def test_container_env_always_caps_cost_and_turns(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ARES_RED_PRICE_CAP", raising=False)
    engine = CaiRedEngine()
    engine._max_turns = 9999  # runaway objective
    env = engine._container_env()
    # Always-on spend cap even when ARES_RED_PRICE_CAP is unset.
    assert env["CAI_PRICE_LIMIT"] == ce._DEFAULT_PRICE_CAP
    # Turn budget clamped to the hard ceiling.
    assert int(env["CAI_MAX_TURNS"]) == ce._MAX_TURNS_CEIL
    # The sandbox alias is sanctioned for the exploit_helper guard.
    assert env["ARES_EXPLOIT_EXTRA_HOST"] == "host.docker.internal"
    assert env["HOME"] == "/work"


def test_container_env_honors_explicit_price_cap(monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_PRICE_CAP", "2.50")
    engine = CaiRedEngine()
    engine._max_turns = 10
    env = engine._container_env()
    assert env["CAI_PRICE_LIMIT"] == "2.50"
    assert int(env["CAI_MAX_TURNS"]) == 10


def test_invoke_cai_raises_when_docker_absent(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ARES_RED_UNSAFE_LOCAL", raising=False)
    monkeypatch.setattr(ce.shutil, "which", lambda name: None)
    engine = CaiRedEngine()
    with pytest.raises(RuntimeError, match="docker not found"):
        engine._invoke_cai("prompt", tmp_path)


# -- reliability guards (ADR-0024) -----------------------------------------


def test_container_env_sets_default_llm_timeout(monkeypatch) -> None:
    monkeypatch.delenv("ARES_RED_LLM_TIMEOUT", raising=False)
    engine = CaiRedEngine()
    engine._max_turns = 10
    env = engine._container_env()
    # Always forwarded so our sitecustomize can cap LiteLLM's request timeout.
    assert env["ARES_RED_LLM_TIMEOUT"] == str(ce._DEFAULT_LLM_TIMEOUT_S)


def test_container_env_honors_explicit_llm_timeout(monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_LLM_TIMEOUT", "30")
    engine = CaiRedEngine()
    engine._max_turns = 10
    assert engine._container_env()["ARES_RED_LLM_TIMEOUT"] == "30"


def test_stall_s_parsed_from_env(monkeypatch) -> None:
    monkeypatch.setenv("ARES_RED_STALL_S", "0")
    assert CaiRedEngine()._stall_s == 0
    monkeypatch.setenv("ARES_RED_STALL_S", "123")
    assert CaiRedEngine()._stall_s == 123


def test_safe_rmtree_removes_reserved_name_file(tmp_path: Path) -> None:
    # CAI (Linux container) can create a file named ``nul`` in the scratch mount;
    # that is a reserved name on Windows. _safe_rmtree must still clear the tree.
    victim = tmp_path / "scratch"
    victim.mkdir()
    (victim / "ordinary.txt").write_text("x", encoding="utf-8")
    nul_path = victim / "nul"
    if os.name == "nt":
        # The bare name is unopenable on Windows (and abspath would rewrite the
        # ``nul`` leaf to the device path), so create it via the \\?\ path built
        # from the ABSOLUTE PARENT + the literal leaf.
        ext = "\\\\?\\" + os.path.join(os.path.abspath(str(victim)), "nul")
        with open(ext, "w") as fh:
            fh.write("")
    else:
        nul_path.write_text("", encoding="utf-8")

    _safe_rmtree(str(victim))
    assert not os.path.exists(str(victim))


def test_safe_rmtree_is_a_noop_on_missing_path(tmp_path: Path) -> None:
    _safe_rmtree(str(tmp_path / "does-not-exist"))  # must not raise


def test_newest_mtime_none_when_empty_then_float(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    assert _newest_mtime(logs) is None
    (logs / "a.jsonl").write_text("{}", encoding="utf-8")
    assert isinstance(_newest_mtime(logs), float)


def test_stall_watchdog_kills_when_log_stays_static(monkeypatch, tmp_path: Path) -> None:
    logs = tmp_path / ".cai" / "logs"
    logs.mkdir(parents=True)  # exists but never grows -> a wedged run
    killed: list[str] = []
    monkeypatch.setattr(ce, "_docker_kill", lambda _bin, name: killed.append(name))

    stop = threading.Event()
    # stall_s=0 + tiny poll: the first poll already exceeds the stall budget.
    _stall_watchdog("docker", "ares-red-xyz", logs, tmp_path / "cai.stdout.log",
                    0, stop, poll_s=0.01)
    assert killed == ["ares-red-xyz"]
    assert (tmp_path / "cai.watchdog.log").exists()


def test_stall_watchdog_stops_without_killing_when_signalled(
    monkeypatch, tmp_path: Path
) -> None:
    logs = tmp_path / ".cai" / "logs"
    logs.mkdir(parents=True)
    killed: list[str] = []
    monkeypatch.setattr(ce, "_docker_kill", lambda _bin, name: killed.append(name))

    stop = threading.Event()
    stop.set()  # already signalled -> the loop exits before any stall check
    _stall_watchdog("docker", "ares-red-xyz", logs, tmp_path / "cai.stdout.log",
                    0, stop, poll_s=0.01)
    assert killed == []


def test_unsafe_local_escape_hatch_bypasses_container(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setenv("ARES_RED_UNSAFE_LOCAL", "1")
    marker = tmp_path / "local.log"

    def _fake_local(self, prompt, workdir):
        return marker

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai_local", _fake_local)
    # If it tried to containerize, this would be hit; it must not be.
    monkeypatch.setattr(
        CaiRedEngine, "_invoke_cai_container",
        lambda self, p, w: (_ for _ in ()).throw(AssertionError("containerized unexpectedly")),
    )
    engine = CaiRedEngine()
    out = engine._invoke_cai("prompt", tmp_path)
    assert out == marker
    err = capsys.readouterr().err
    assert "ARES_RED_UNSAFE_LOCAL" in err and "isolation" in err.lower()
