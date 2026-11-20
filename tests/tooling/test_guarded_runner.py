"""GuardedRunner: scope check first, then a real subprocess (tasks 2.1-2.3)."""

import json
import os
import subprocess
import sys
import time

import pytest

from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner, sanitized_env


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


def test_sanitized_env_strips_proxy_and_secrets() -> None:
    src = {"PATH": "/usr/bin", "HOME": "/h", "AWS_SECRET": "x", "OPENAI_API_KEY": "k"}
    extra = {
        "HTTPS_PROXY": "http://proxy:3128",
        "http_proxy": "http://proxy:3128",
        "GITHUB_TOKEN": "t",
        "MY_API_KEY": "allowed",
        "PORT": "4001",
    }
    env = sanitized_env(extra, allow_secrets={"MY_API_KEY"}, source=src)
    assert env["PATH"] == "/usr/bin" and env["PORT"] == "4001"
    assert "HTTPS_PROXY" not in env and "http_proxy" not in env
    assert "GITHUB_TOKEN" not in env and "OPENAI_API_KEY" not in env and "AWS_SECRET" not in env
    assert env["MY_API_KEY"] == "allowed"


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
    res = runner.run([sys.executable, "-c", code], target="localhost", env={"PORT": "1"})
    seen = json.loads(res.stdout)
    assert "HTTPS_PROXY" not in seen and "ARES_FAKE_SECRET" not in seen
    assert seen["npm_config_offline"] == "true" and seen["PORT"] == "1"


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
