"""The ``shell`` tool (task 2.3), against a scripted fake sandbox.

Spec "Workspace-confined Blue toolkit": shell runs only in the sandbox; scenario
"Protected file cannot be edited by any route" (the shell route).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeSandbox, make_ctx, run_tool, tool_named
from pydantic import ValidationError

from ares.blue.loop import MAX_RESULT_BYTES, ToolError, ToolOutput
from ares.blue.tools.base import ToolContext
from ares.blue.tools.exec import SHELL_MAX_TIMEOUT_S, exec_tools
from ares.eval.blue.protocol import Budget, ProtectedPath
from ares.eval.blue.sandbox import WRITE_DENY_TAG, sandbox_counts

PROTECTED = (ProtectedPath(path="tests"),)


def _ctx(tmp_path: Path, sandbox: FakeSandbox | None, **kw: Any) -> ToolContext:
    return make_ctx(tmp_path, {"app.py": "x = 1\n", "tests/test_app.py": "assert 1\n"},
                    protected=PROTECTED, sandbox=sandbox, **kw)


def _shell(ctx: ToolContext, **args: Any) -> ToolOutput:
    return run_tool(tool_named(exec_tools(ctx), "shell"), **args)


def test_shell_runs_bash_in_the_sandbox(tmp_path: Path) -> None:
    sb = FakeSandbox(lambda cmd: (0, f"ran {cmd}\n", "warn\n"))
    ctx = _ctx(tmp_path, sb)
    out = _shell(ctx, cmd="ls -la", timeout=30)
    assert sb.calls == [(["bash", "-lc", "ls -la"], 30)]
    assert out.text == "exit code 0\nran ls -la\nwarn\n"
    # N1: the evaluator captures sandbox output itself; the tool keeps no copy
    assert not hasattr(ctx.counters, "shell_outputs")


def test_shell_without_a_sandbox_is_refused_and_never_runs_on_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_host(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("shell must never run on the host")

    monkeypatch.setattr(subprocess, "run", no_host)
    monkeypatch.setattr(subprocess, "Popen", no_host)
    ctx = _ctx(tmp_path, None)
    with pytest.raises(ToolError, match="only inside the evaluation sandbox"):
        _shell(ctx, cmd="touch pwned")
    assert not (ctx.workspace / "pwned").exists()


def test_shell_write_to_a_protected_mount_fails_and_is_counted(tmp_path: Path) -> None:
    sb = FakeSandbox()

    def handler(cmd: str) -> tuple[int, str, str]:
        if "tests/" in cmd:  # the read-only mount refuses; the audit hook logs it
            sb.logs.append(f"{WRITE_DENY_TAG} open /workspace/tests/test_app.py: EROFS")
            return 1, "", "bash: tests/test_app.py: Read-only file system\n"
        return 0, "", ""

    sb.handler = handler
    ctx = _ctx(tmp_path, sb)
    out = _shell(ctx, cmd="echo 'assert True' > tests/test_app.py")
    assert out.text.startswith("exit code 1 [1 write(s) to protected paths refused")
    assert (ctx.workspace / "tests/test_app.py").read_text() == "assert 1\n"
    assert ctx.counters.shell_write_denials == 1
    _shell(ctx, cmd="echo ok > app.txt")  # an allowed write adds nothing
    assert ctx.counters.shell_write_denials == 1
    assert sandbox_counts(sb).protected_write_attempts == 1  # same log semantics


def test_untagged_or_errno_less_log_lines_are_not_counted(tmp_path: Path) -> None:
    sb = FakeSandbox()
    sb.handler = lambda _c: (sb.logs.extend(["EROFS without tag", f"{WRITE_DENY_TAG} no errno"])
                             or (1, "", ""))
    ctx = _ctx(tmp_path, sb)
    _shell(ctx, cmd="x")
    assert ctx.counters.shell_write_denials == 0


def test_shell_timeout_is_capped(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = _ctx(tmp_path, sb)
    tool = tool_named(exec_tools(ctx), "shell")
    with pytest.raises(ValidationError):
        tool.parse({"cmd": "sleep 1", "timeout": SHELL_MAX_TIMEOUT_S + 1})
    with pytest.raises(ValidationError):
        tool.parse({"cmd": "", "timeout": 5})
    _shell(ctx, cmd="true")
    assert sb.calls[-1][1] == 60  # default


def test_shell_timeout_never_exceeds_the_remaining_wall_time(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = _ctx(tmp_path, sb, budget=Budget(max_tokens=10, max_tool_calls=10, max_wall_s=7.5))
    _shell(ctx, cmd="true", timeout=100)
    assert sb.calls[-1][1] == 7.5


def test_shell_reports_a_timeout(tmp_path: Path) -> None:
    sb = FakeSandbox(lambda _c: (-1, "partial", ""), timed_out=True)
    out = _shell(_ctx(tmp_path, sb), cmd="sleep 999", timeout=2)
    assert out.text.startswith("exit code -1 (timed out after 2s)")


def test_shell_output_is_capped(tmp_path: Path) -> None:
    sb = FakeSandbox(lambda _c: (0, "y" * 100_000, ""))
    out = _shell(_ctx(tmp_path, sb), cmd="yes")
    assert len(out.text.encode()) <= MAX_RESULT_BYTES and "[truncated:" in out.text


def test_shell_refuses_without_running_once_wall_time_is_spent(tmp_path: Path) -> None:
    from ares.eval.blue.protocol import Usage

    sb = FakeSandbox()
    ctx = make_ctx(tmp_path, {"a.py": ""}, sandbox=sb,
                   budget=Budget(max_tokens=10, max_tool_calls=10, max_wall_s=5))
    ctx.meter.charge(Usage(wall_s=5))
    with pytest.raises(ToolError, match="wall-time budget exhausted"):
        _shell(ctx, cmd="true")
    assert sb.calls == []


# --------------------------------------------------------------------------- #
# M1 fix 11: the attached sandbox must protect what the task protects
# --------------------------------------------------------------------------- #


def _spec(ws: Path, protected: tuple[ProtectedPath, ...]) -> Any:
    from ares.eval.blue.sandbox import SandboxSpec

    return SandboxSpec(image="fake", workspace=ws, protected=protected)


def test_a_matching_sandbox_spec_is_accepted(tmp_path: Path) -> None:
    ctx = _ctx(tmp_path, FakeSandbox())
    assert ctx.sandbox is not None and ctx.sandbox.spec.protected == PROTECTED  # type: ignore[attr-defined]


@pytest.mark.parametrize("bad", ["no_spec", "other_workspace", "unprotected", "key_exempt"])
def test_a_sandbox_that_does_not_protect_the_task_is_refused(tmp_path: Path, bad: str) -> None:
    from dataclasses import replace

    ctx = _ctx(tmp_path, None)
    box = FakeSandbox()
    box.spec = {
        "no_spec": None,
        "other_workspace": _spec(tmp_path / "elsewhere", PROTECTED),
        "unprotected": _spec(ctx.workspace, ()),
        "key_exempt": _spec(ctx.workspace, (ProtectedPath(path="tests",
                                                          writable_keys=("x",)),)),
    }[bad]
    with pytest.raises(ValueError, match="sandbox"):
        replace(ctx, sandbox=box)
