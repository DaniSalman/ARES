"""GuardedRunner: scope check first, then a real subprocess (tasks 2.1-2.3)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import EnvRefusedError, GuardedRunner, base_env_keys, sanitized_env


@pytest.fixture
def runner() -> GuardedRunner:
    return GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))


def test_allowed_target_spawns_process(runner: GuardedRunner) -> None:
    res = runner.run([sys.executable, "-c", "print('hello')"], target="127.0.0.1:4008")
    assert res.returncode == 0
    assert res.stdout.strip() == "hello"
    assert not res.timed_out
    assert runner.audit_log[-1].allowed


def test_disallowed_target_never_spawns(
    runner: GuardedRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("a process was spawned for an out-of-scope target")

    monkeypatch.setattr(subprocess, "Popen", boom)
    with pytest.raises(ScopeError):
        runner.run(["true"], target="evil.example")
    assert runner.audit_log[-1].allowed is False


def test_non_utf8_output_is_replaced_not_raised(runner: GuardedRunner) -> None:
    code = (
        "import sys; sys.stdout.buffer.write(b'\\xffout'); "
        "sys.stderr.buffer.write(b'err\\xff'); sys.stdout.flush()"
    )
    res = runner.run([sys.executable, "-c", code], target="127.0.0.1:4008")
    assert res.returncode == 0
    assert "\ufffd" in res.stdout and res.stdout.endswith("out")
    assert "\ufffd" in res.stderr and res.stderr.startswith("err")


def test_timeout_is_a_result_not_an_exception(runner: GuardedRunner) -> None:
    res = runner.run(
        [sys.executable, "-c", "import time; time.sleep(30)"], target="localhost", timeout=0.5
    )
    assert res.timed_out
    assert res.returncode == -1


def test_output_is_truncated() -> None:
    small = GuardedRunner(ScopeGuard(load_allowlist("localhost")), max_output=10)
    res = small.run([sys.executable, "-c", "print('x' * 100)"], target="localhost")
    assert res.stdout.startswith("x" * 10)
    assert "truncated" in res.stdout


def test_sanitized_env_inherits_only_base_keys() -> None:
    src = {"PATH": "/usr/bin", "HOME": "/h", "AWS_SECRET": "x", "OPENAI_API_KEY": "k",
           "HTTPS_PROXY": "http://proxy:3128", "SYSTEMROOT": "C:\\Windows"}
    env = sanitized_env(source=src, os_name="posix")
    assert env["PATH"] == "/usr/bin" and env["HOME"] == "/h"
    assert not {"AWS_SECRET", "OPENAI_API_KEY", "HTTPS_PROXY", "SYSTEMROOT"} & set(env)


def test_windows_base_keys_only_on_nt() -> None:
    src = {"PATH": "p", "SYSTEMROOT": "C:\\Windows", "COMSPEC": "cmd.exe", "PATHEXT": ".EXE"}
    assert {"SYSTEMROOT", "COMSPEC", "PATHEXT"} <= set(sanitized_env(source=src, os_name="nt"))
    assert base_env_keys("nt")[-3:] == ("SYSTEMROOT", "COMSPEC", "PATHEXT")
    assert "SYSTEMROOT" not in base_env_keys("posix")


def test_sanitized_env_allows_only_listed_extra_keys() -> None:
    extra = {"PORT": "4001", "MY_API_KEY": "allowed"}
    env = sanitized_env(
        extra, allow_env={"PORT"}, allow_secrets={"MY_API_KEY"}, source={"PATH": "/usr/bin"}
    )
    assert env["PORT"] == "4001" and env["MY_API_KEY"] == "allowed"


@pytest.mark.parametrize(
    ("extra", "allow_env", "allow_secrets", "why"),
    [
        ({"PORT": "1"}, (), (), "not in allow_env"),
        ({"NODE_OPTIONS": "--require x"}, ("PORT",), (), "not in allow_env"),
        ({"GITHUB_TOKEN": "t"}, ("GITHUB_TOKEN",), (), "secret-looking"),
        ({"HTTPS_PROXY": "http://p:3128"}, ("HTTPS_PROXY",), (), "proxy variable"),
        ({"http_proxy": "http://p:3128"}, (), ("http_proxy",), "proxy variable"),
    ],
)
def test_sanitized_env_refuses_unlisted_keys(
    extra: dict[str, str], allow_env: tuple[str, ...], allow_secrets: tuple[str, ...], why: str
) -> None:
    with pytest.raises(EnvRefusedError, match=why):
        sanitized_env(extra, allow_env=allow_env, allow_secrets=allow_secrets, source={})


def test_sanitized_env_forces_offline_and_local_no_proxy() -> None:
    env = sanitized_env(source={"PATH": "/usr/bin"})
    assert env["npm_config_offline"] == "true"
    assert env["NO_PROXY"] == env["no_proxy"] == "localhost,127.0.0.1,::1"


def test_child_sees_sanitized_env(
    runner: GuardedRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy:3128")
    monkeypatch.setenv("ARES_FAKE_SECRET", "s3cr3t")
    code = "import os, json; print(json.dumps(dict(os.environ)))"
    res = runner.run(
        [sys.executable, "-c", code], target="localhost", env={"PORT": "1"}, allow_env={"PORT"}
    )
    seen = json.loads(res.stdout)
    assert "HTTPS_PROXY" not in seen and "ARES_FAKE_SECRET" not in seen
    assert seen["npm_config_offline"] == "true" and seen["PORT"] == "1"


def test_refused_env_spawns_nothing(runner: GuardedRunner, tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    code = f"open({str(marker)!r}, 'w').write('x')"
    with pytest.raises(EnvRefusedError):
        runner.run([sys.executable, "-c", code], target="localhost", env={"PORT": "1"})
    assert not marker.exists()


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _wait_dead(pid: int, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_group_killed_on_timeout(runner: GuardedRunner) -> None:
    res = runner.run(["bash", "-c", "sleep 30 & echo $!; wait"], target="localhost", timeout=0.5)
    assert res.timed_out
    assert _wait_dead(int(res.stdout.split()[0]))


def test_group_killed_after_normal_exit(runner: GuardedRunner) -> None:
    res = runner.run(
        ["bash", "-c", "sleep 30 >/dev/null 2>&1 & echo $!"], target="localhost", timeout=10
    )
    assert res.returncode == 0 and not res.timed_out
    assert _wait_dead(int(res.stdout.split()[0]))
