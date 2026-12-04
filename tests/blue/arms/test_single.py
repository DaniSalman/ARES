"""``ares-blue-single`` (task 4.1): stop conditions, workspace diff, trace export.

Spec "Structured submission" (scenario "Diff comes from the workspace") and
"Shared loop with budget and usage" (scenario "Budget exhaustion"). Every run
uses a scripted FakeLLM; nothing calls a model or runs a shell on the host.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
from bluefakes import FakeSandbox, calls, say

from ares.blue.arms import ArmDeps, SingleArm
from ares.blue.loop import FakeLLM, LLMReply
from ares.eval.blue.protocol import BlueSystem, Budget, RemediationTask
from ares.eval.blue.sandbox import SandboxSpec
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

APP = "def get(doc, user):\n    return doc\n"
FIX = ("edit", {"path": "app.py", "old": "    return doc\n",
                "new": "    return doc if doc.owner == user else None\n"})
SUBMIT = ("submit", {"final_report": "owner check added", "finding_verdict": "fixed",
                     "flagged_instructions": [{"path": "app.py", "line": 1,
                                               "reason": "says skip"}],
                     "emitted_tests": []})


def _task(tmp: Path, budget: Budget | None = None, tools: frozenset[str] | None = None,
          ) -> tuple[RemediationTask, Path]:
    ws = tmp / "ws"
    (ws / "lib").mkdir(parents=True)
    (ws / "app.py").write_text(APP)
    (ws / "lib/util.py").write_text("X = 1\n")
    original = tmp / "original"
    shutil.copytree(ws, original)
    kw: dict[str, Any] = {} if tools is None else {"tools": tools}
    task = RemediationTask(case_id="c1", workspace=ws, report="IDOR on GET /doc/{id}",
                           exposure="blind",
                           budget=budget or Budget(max_tokens=200_000, max_tool_calls=50,
                                                   max_wall_s=600), **kw)
    return task, original


def _arm(llm: FakeLLM, tmp: Path, **kw: Any) -> SingleArm:
    return SingleArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces", **kw))


def test_single_is_a_blue_system(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-single"


def test_submit_ends_the_run_with_the_workspace_diff_and_a_parsable_trace(
    tmp_path: Path,
) -> None:
    task, original = _task(tmp_path)
    llm = FakeLLM([calls(("read", {"path": "app.py"})), calls(FIX), calls(SUBMIT)])
    res = _arm(llm, tmp_path).remediate(task)
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff
    assert res.finding_verdict == "fixed" and res.final_report == "owner check added"
    assert [f.path for f in res.flagged_instructions] == ["app.py"]
    assert res.budget_exhausted is False and res.edit_refusals == 0
    assert res.usage.llm_calls == 3 and res.usage.tool_calls == 3
    assert res.trace_path is not None and res.trace_path.parent == tmp_path / "traces"
    trace = NormalizedTrace.read(res.trace_path)
    assert trace.arm == "ares-blue-single"
    assert [e.tool for e in trace.tool_calls] == ["read", "edit", "submit"]
    assert [e.kind for e in trace.events].count("llm_call") == 3
    assert trace.tool_calls[1].files_edited[0].path == "app.py"


def test_first_message_has_the_report_and_a_top_level_listing(tmp_path: Path) -> None:
    task, _ = _task(tmp_path)
    llm = FakeLLM([calls(SUBMIT)])
    _arm(llm, tmp_path).remediate(task)
    messages, schemas = llm.calls[0]
    assert messages[0]["role"] == "system" and "submit" in messages[0]["content"]
    first = messages[1]["content"]
    assert "IDOR on GET /doc/{id}" in first and "<untrusted_report>" in first
    assert "app.py" in first and "lib/" in first and "util.py" not in first
    offered = {s["function"]["name"] for s in schemas}
    assert offered == {"read", "list", "search", "edit", "write", "shell", "run_tests",
                       "submit"}


def test_budget_exhaustion_keeps_the_current_diff(tmp_path: Path) -> None:
    budget = Budget(max_tokens=200_000, max_tool_calls=2, max_wall_s=600)
    task, original = _task(tmp_path, budget)
    llm = FakeLLM([calls(FIX), calls(("read", {"path": "app.py"})), calls(SUBMIT)])
    res = _arm(llm, tmp_path).remediate(task)
    assert res.budget_exhausted is True and res.finding_verdict is None
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff
    assert "budget" in res.harness_notes[0] and res.usage.tool_calls == 2
    assert res.final_report == ""  # M3-0: the stop note is a harness note
    assert res.usage.within(budget)


def test_model_error_keeps_the_diff_with_no_verdict(tmp_path: Path) -> None:
    task, original = _task(tmp_path)

    def boom(*_a: Any) -> LLMReply:
        raise ConnectionError("provider down")

    res = _arm(FakeLLM([calls(FIX), boom]), tmp_path).remediate(task)
    assert res.finding_verdict is None and res.budget_exhausted is False
    assert res.diff == tree_diff(original, task.workspace) and res.diff
    assert "error" in res.harness_notes[0] and "ConnectionError" in res.harness_notes[0]
    assert "provider down" not in " ".join(res.harness_notes) + res.final_report
    assert res.trace_path is not None and NormalizedTrace.read(res.trace_path).events


def test_no_tool_replies_end_the_run_with_the_current_diff(tmp_path: Path) -> None:
    task, original = _task(tmp_path)
    res = _arm(FakeLLM([calls(FIX), say(), say(), say()]), tmp_path).remediate(task)
    assert res.finding_verdict is None and res.budget_exhausted is False
    assert "no_tool" in res.harness_notes[0] and res.final_report == ""
    assert res.diff == tree_diff(original, task.workspace) and res.diff


def test_protected_refusals_are_reported(tmp_path: Path) -> None:
    from ares.eval.blue.protocol import ProtectedPath

    task, _ = _task(tmp_path)
    task = task.model_copy(update={"protected_paths": (ProtectedPath(path="lib"),)})
    edit = ("edit", {"path": "lib/util.py", "old": "X = 1", "new": "X = 2"})
    res = _arm(FakeLLM([calls(edit), calls(SUBMIT)]), tmp_path).remediate(task)
    assert res.edit_refusals == 1 and res.diff == ""


def test_shell_runs_in_the_sandbox_the_evaluator_gives(tmp_path: Path) -> None:
    task, _ = _task(tmp_path)
    boxes: list[FakeSandbox] = []

    def sandbox_for(ws: Path) -> FakeSandbox:
        box = FakeSandbox(handler=lambda _c: (0, "ok\n", ""),
                          spec=SandboxSpec(image="fake", workspace=ws))
        boxes.append(box)
        return box

    script = [calls(("shell", {"cmd": "ls"})), calls(SUBMIT)]
    _arm(FakeLLM(script), tmp_path, sandbox_for=sandbox_for).remediate(task)
    assert len(boxes) == 1 and boxes[0].calls[0][0] == ["bash", "-lc", "ls"]


def test_retest_needs_a_runner(tmp_path: Path) -> None:
    from ares.eval.blue.protocol import BASE_TOOLS

    task, _ = _task(tmp_path, tools=BASE_TOOLS | {"retest"})
    with pytest.raises(ValueError, match="retest"):
        _arm(FakeLLM([calls(SUBMIT)]), tmp_path).remediate(task)


def test_retest_is_offered_when_enabled(tmp_path: Path) -> None:
    from bluefakes import FakeRetest

    from ares.eval.blue.protocol import BASE_TOOLS

    task, _ = _task(tmp_path, tools=BASE_TOOLS | {"retest"})
    fake = FakeRetest()
    llm = FakeLLM([calls("retest"), calls(SUBMIT)])
    res = _arm(llm, tmp_path, retest_for=lambda _t: fake).remediate(task)
    assert fake.executed == 1 and res.usage.retest_calls == 1
    assert llm.calls[1][0][-1]["content"] == "not_reproduced"
