"""Offline tests for the Red engine's operator controls: ``preflight`` and ``abort``.

These back the web console's Stop button and its pre-start checks. No docker is run,
no container started and no model reached: ``subprocess.run`` / ``shutil.which`` and
``_docker_kill`` are faked.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

import ares.red.cai_engine as ce
from ares.red.cai_engine import CaiRedEngine
from ares.red.engine import Objective, Target


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARES_RED_UNSAFE_LOCAL", raising=False)
    monkeypatch.delenv("ARES_RED_SANDBOX_IMAGE", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "dummy")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)


def _which_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ce.shutil, "which", lambda name: "/usr/local/bin/docker" if name == "docker" else None)


class _Result:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode


def test_preflight_reports_missing_docker(monkeypatch) -> None:
    monkeypatch.setattr(ce.shutil, "which", lambda name: None)
    assert "docker was not found" in (CaiRedEngine().preflight() or "")


def test_preflight_reports_missing_model_key(monkeypatch) -> None:
    _which_docker(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY")
    assert "no model API key" in (CaiRedEngine().preflight() or "")


def test_preflight_reports_a_missing_image_with_the_build_command(monkeypatch) -> None:
    _which_docker(monkeypatch)
    seen: dict = {}

    def _run(argv, **kwargs):
        seen["argv"] = argv
        return _Result(1)

    monkeypatch.setattr(ce.subprocess, "run", _run)
    problem = CaiRedEngine().preflight() or ""
    assert seen["argv"][-3:] == ["image", "inspect", "ares-red-sandbox:latest"]
    assert "docker build -t ares-red-sandbox:latest -f docker/red-sandbox/Dockerfile ." in problem


def test_preflight_ready_when_docker_image_and_key_exist(monkeypatch) -> None:
    _which_docker(monkeypatch)
    monkeypatch.setenv("ARES_RED_SANDBOX_IMAGE", "custom:1")
    seen: dict = {}

    def _run(argv, **kwargs):
        seen["argv"] = argv
        return _Result(0)

    monkeypatch.setattr(ce.subprocess, "run", _run)
    assert CaiRedEngine().preflight() is None
    assert seen["argv"][-1] == "custom:1"  # inspect only: no container was started
    assert "run" not in seen["argv"]


def test_preflight_survives_docker_errors(monkeypatch) -> None:
    _which_docker(monkeypatch)

    def _boom(argv, **kwargs):
        raise OSError("daemon down")

    monkeypatch.setattr(ce.subprocess, "run", _boom)
    assert "daemon down" in (CaiRedEngine().preflight() or "")


def test_abort_before_launch_never_starts_the_container(monkeypatch, tmp_path: Path) -> None:
    _which_docker(monkeypatch)
    launched: list = []
    monkeypatch.setattr(ce.subprocess, "run", lambda argv, **kw: launched.append(argv))
    engine = CaiRedEngine()
    engine.abort()  # no container yet: returns at once
    out = engine._invoke_cai_container("prompt", tmp_path)
    assert launched == []
    assert "ABORTED BEFORE LAUNCH" in out.read_text()
    assert engine._container_name is None


def test_abort_kills_the_running_container(monkeypatch, tmp_path: Path) -> None:
    _which_docker(monkeypatch)
    running = threading.Event()
    killed: list[tuple[str, str]] = []
    release = threading.Event()

    def _docker_run(argv, **kwargs):
        running.set()
        release.wait(10)  # "docker run" blocks until the container is killed
        return _Result(137)

    def _kill(docker_bin: str, name: str) -> None:
        killed.append((docker_bin, name))
        release.set()

    monkeypatch.setattr(ce.subprocess, "run", _docker_run)
    monkeypatch.setattr(ce, "_docker_kill", _kill)
    engine = CaiRedEngine()
    worker = threading.Thread(
        target=engine._invoke_cai_container, args=("prompt", tmp_path), daemon=True)
    worker.start()
    assert running.wait(5)
    assert engine._container_name and engine._container_name.startswith("ares-red-")

    engine.abort()
    worker.join(5)

    assert not worker.is_alive()
    assert killed and killed[0] == ("/usr/local/bin/docker", killed[0][1])
    assert killed[0][1].startswith("ares-red-")
    assert engine._container_name is None  # the run is over, nothing left to kill


def test_a_later_run_is_not_poisoned_by_an_earlier_abort(monkeypatch, tmp_path: Path) -> None:
    session = tmp_path / "session.jsonl"
    session.write_text("", encoding="utf-8")
    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", lambda self, prompt, workdir: session)
    engine = CaiRedEngine()
    engine.abort()
    assert engine._abort_requested.is_set()
    trace = engine.run(Target("http://127.0.0.1:8099", "127.0.0.1"), Objective(vuln_classes=()))
    assert trace.steps == [] and not engine._abort_requested.is_set()
