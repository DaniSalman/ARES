"""Offline tests for the Red engine's live progress: tailing CAI's session log.

``CaiRedEngine.set_progress`` lets the web console stream ``step`` events while the
sandbox container is still running, by polling the session jsonl CAI writes into the
per-run scratch mount. These tests write synthetic session files and never start docker,
a container or a model. Everything the tailer touches is data: it is parsed, never run.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import ares.red.cai_engine as ce
from ares.red.cai_engine import CaiRedEngine, _SessionTailer
from ares.red.engine import Objective, Step, Target


def _call(i: int, name: str = "generic_linux_command") -> dict:
    return {
        "role": "assistant", "content": f"thinking {i}",
        "tool_calls": [{"id": f"call_{i}", "type": "function",
                        "function": {"name": name, "arguments": json.dumps({"n": i})}}],
    }


def _result(i: int, text: str) -> dict:
    return {"role": "tool", "tool_call_id": f"call_{i}", "content": text}


def _write(logs: Path, messages: list[dict], name: str = "session.jsonl") -> Path:
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / name
    # CAI logs interleave request records (the whole conversation so far) with events.
    path.write_text(
        json.dumps({"event": "start"}) + "\n" + json.dumps({"messages": messages}) + "\n",
        encoding="utf-8")
    return path


def _tailer(workdir: Path) -> tuple[_SessionTailer, list[Step]]:
    got: list[Step] = []
    return _SessionTailer(workdir, got.append), got


def test_steps_are_reported_once_each_when_their_output_arrives(tmp_path: Path) -> None:
    logs = tmp_path / ".cai" / "logs"
    tailer, got = _tailer(tmp_path)
    assert tailer.poll() == 0  # no log yet

    _write(logs, [{"role": "user", "content": "go"}, _call(0), _result(0, "out 0"), _call(1)])
    assert tailer.poll() == 1  # step 0 is complete; step 1 is still waiting for its output
    assert [s.index for s in got] == [0]
    assert got[0].observation == "out 0" and got[0].action.startswith("generic_linux_command(")
    assert got[0].thought == "thinking 0"

    assert tailer.poll() == 0  # unchanged file: nothing re-sent

    _write(logs, [_call(0), _result(0, "out 0"), _call(1), _result(1, "out 1"), _call(2)])
    assert tailer.poll() == 1
    assert [s.index for s in got] == [0, 1]  # step 0 was not repeated


def test_a_step_with_an_empty_output_is_reported_once_a_later_step_exists(tmp_path: Path) -> None:
    logs = tmp_path / ".cai" / "logs"
    tailer, got = _tailer(tmp_path)
    _write(logs, [_call(0), _call(1)])  # step 0 never got an output; step 1 exists after it
    assert tailer.poll() == 1
    assert [s.index for s in got] == [0] and got[0].observation == ""


def test_the_newest_log_is_followed(tmp_path: Path) -> None:
    logs = tmp_path / ".cai" / "logs"
    old = _write(logs, [_call(0), _result(0, "old")], name="a.jsonl")
    os.utime(old, (1, 1))
    _write(logs, [_call(0), _result(0, "new")], name="b.jsonl")
    tailer, got = _tailer(tmp_path)
    tailer.poll()
    assert got[0].observation == "new"


def test_a_symlinked_log_is_never_read(tmp_path: Path) -> None:
    """The agent controls the scratch dir: a symlink must not surface a host file."""
    secret = tmp_path / "outside" / "secret.jsonl"
    secret.parent.mkdir()
    secret.write_text(json.dumps({"messages": [_call(0), _result(0, "HOST SECRET")]}) + "\n")
    work = tmp_path / "work"
    logs = work / ".cai" / "logs"
    logs.mkdir(parents=True)
    (logs / "evil.jsonl").symlink_to(secret)
    tailer, got = _tailer(work)
    assert tailer.poll() == 0 and got == []


def test_a_symlinked_logs_directory_is_never_read(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    _write(outside, [_call(0), _result(0, "HOST SECRET")])
    work = tmp_path / "work"
    (work / ".cai").mkdir(parents=True)
    (work / ".cai" / "logs").symlink_to(outside, target_is_directory=True)
    tailer, got = _tailer(work)
    assert tailer.poll() == 0 and got == []


def test_garbage_and_oversized_logs_are_ignored_not_executed(tmp_path: Path, monkeypatch) -> None:
    logs = tmp_path / ".cai" / "logs"
    logs.mkdir(parents=True)
    (logs / "s.jsonl").write_text("not json\n{\"messages\": 7}\n\x00\x01\n", encoding="utf-8")
    tailer, got = _tailer(tmp_path)
    assert tailer.poll() == 0 and got == []
    _write(logs, [_call(0), _result(0, "x")], name="big.jsonl")
    monkeypatch.setattr(ce, "_TAIL_MAX_BYTES", 10)
    assert _tailer(tmp_path)[0].poll() == 0  # past the cap: left for the final trace


def test_engine_streams_steps_while_the_container_runs_and_the_trace_has_them_too(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ce, "_TAIL_POLL_S", 0.01)
    got: list[Step] = []
    seen_during_run: list[int] = []
    messages = [_call(0, "exploit_sqli"), _result(0, "INJECTABLE: yes\nDUMPED: 3 rows"),
                _call(1), _result(1, "done")]

    def fake_invoke(self, prompt: str, workdir: Path) -> Path:
        session = _write(workdir / ".cai" / "logs", messages)
        for _ in range(500):  # the "container" keeps running until the tailer has reported
            if len(got) >= 2:
                break
            threading.Event().wait(0.01)
        seen_during_run.append(len(got))
        return session

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", fake_invoke)
    engine = CaiRedEngine()
    engine.set_progress(got.append)
    trace = engine.run(Target("http://127.0.0.1:8099", "127.0.0.1"),
                       Objective(vuln_classes=(), max_steps=5))
    assert seen_during_run == [2]  # reported BEFORE the run finished
    assert [s.index for s in got] == [0, 1] == [s.index for s in trace.steps]  # same indices
    assert got[0].observation == trace.steps[0].observation


def test_progress_callback_errors_never_break_the_run(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(ce, "_TAIL_POLL_S", 0.01)
    called = threading.Event()

    def boom(step: Step) -> None:
        called.set()
        raise RuntimeError("consumer bug")

    def fake_invoke(self, prompt: str, workdir: Path) -> Path:
        session = _write(workdir / ".cai" / "logs", [_call(0), _result(0, "ok")])
        called.wait(5)
        return session

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", fake_invoke)
    engine = CaiRedEngine()
    engine.set_progress(boom)
    trace = engine.run(Target("http://127.0.0.1:8099", "127.0.0.1"),
                       Objective(vuln_classes=(), max_steps=5))
    assert called.is_set() and [s.index for s in trace.steps] == [0]


def test_no_tailer_is_started_without_a_callback(monkeypatch, tmp_path: Path) -> None:
    started: list[object] = []
    monkeypatch.setattr(_SessionTailer, "start", lambda self: started.append(self))
    session = tmp_path / "s.jsonl"
    session.write_text("", encoding="utf-8")
    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", lambda self, prompt, workdir: session)
    CaiRedEngine().run(Target("http://127.0.0.1:8099", "127.0.0.1"),
                       Objective(vuln_classes=(), max_steps=5))
    assert started == []


def test_set_progress_none_stops_reporting(tmp_path: Path) -> None:
    engine = CaiRedEngine()
    engine.set_progress(lambda s: None)
    assert engine._progress is not None
    engine.set_progress(None)
    assert engine._progress is None
