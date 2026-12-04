"""Held-diff delivery at a limit stop (task 4.1; blue-v2-arms "No budget display and held-diff
delivery at a limit stop"). A scripted FakeLLM and a manual clock; no model.

The tests drive a minimal arm built from the shared v2 pieces (``open_run``, the v2 prompt and
``v2_finish``): the real arms (tasks 5.1, 5.4) end through the same ``v2_finish``."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from armkit import FIX, SUBMIT, make_task
from bluefakes import FakeClock, calls

from ares.blue.arms.base import (
    ArmDeps,
    export_trace,
    first_message,
    open_run,
    scratch_dir,
    snapshot,
    trace_file,
)
from ares.blue.arms.v2_common import limit_stop_kind, v2_finish
from ares.blue.loop import SUBMIT as SUBMIT_TOOL
from ares.blue.loop import BudgetMeter, FakeLLM, LLMReply, LoopOutcome
from ares.blue.prompts import system_prompt_v2
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Budget, RemediationResult, RemediationTask, Usage

BUDGET_TALK = re.compile(
    r"budget|reserve|limit|remaining|calls? (left|remain)|tokens? (left|remain)|time left|"
    r"wall|deadline", re.IGNORECASE)


def run_arm(task: RemediationTask, llm: FakeLLM, tmp: Path, clock: FakeClock | None = None,
            diag: V2Diagnostics | None = None) -> tuple[RemediationResult, V2Diagnostics]:
    diag = diag or V2Diagnostics()
    deps = ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces", clock=clock)
    with scratch_dir("v2-limit-") as scratch:
        pristine = snapshot(task.workspace, scratch)
        meter = BudgetMeter(task.budget, clock=clock)
        run = open_run(task, deps, llm=llm, meter=meter, pristine=pristine)
        try:
            names = [n for n in run.tools if n != SUBMIT_TOOL]
            outcome = run.loop.run(
                system_prompt_v2(task, "raw", run.tools),
                [{"role": "user", "content": first_message(run.ctx)}], names, (SUBMIT_TOOL,))
            path = trace_file(deps, task, "ares-blue-v2")
            export_trace(path, [run.tracer], run_id="c1:v2", arm="ares-blue-v2")
            return v2_finish(run.ctx, outcome, usage=meter.usage, trace_path=path,
                             budget=task.budget, diag=diag), diag
        finally:
            run.close()
            run.tracer.shutdown()


def _slow(clock: FakeClock, seconds: float, *tool_calls: Any):  # type: ignore[no-untyped-def]
    """A scripted reply that takes ``seconds`` of wall time."""
    def step(_messages: Any, _schemas: Any) -> LLMReply:
        clock.advance(seconds)
        return calls(*tool_calls)

    return step


def _notes(res: RemediationResult) -> str:
    return "\n".join(res.harness_notes)


def test_a_time_limit_stop_delivers_the_held_diff_with_the_note(tmp_path: Path) -> None:
    clock = FakeClock()
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=10**6, max_tool_calls=100,
                                                max_wall_s=1800))
    llm = FakeLLM([calls(FIX), _slow(clock, 2000.0, ("read", {"path": "app.py"})),
                   calls(SUBMIT)])  # the submit must never be reached
    res, diag = run_arm(task, llm, tmp_path, clock)
    assert "doc.owner" in res.diff  # the diff as it stands
    assert res.final_report == "" and res.finding_verdict is None
    assert res.budget_exhausted is True and res.stopped_by == "budget"
    assert "limit_stop: time" in res.harness_notes
    assert diag.limit_stop == "time" and '"limit_stop": "time"' in _notes(res)
    assert llm.remaining == 1  # no further model call after the stop
    assert res.usage.llm_calls == 2 and res.usage.tool_calls == 2  # and no further tool call


def test_a_tool_call_ceiling_stop_is_kind_calls(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=10**6, max_tool_calls=2,
                                                max_wall_s=1800))
    llm = FakeLLM([calls(FIX), calls(("read", {"path": "app.py"})), calls(SUBMIT)])
    res, _ = run_arm(task, llm, tmp_path)
    assert "limit_stop: calls" in res.harness_notes and "doc.owner" in res.diff
    assert res.final_report == "" and res.finding_verdict is None


def test_a_token_ceiling_stop_is_kind_tokens(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=20000, max_tool_calls=100,
                                                max_wall_s=1800))
    first = LLMReply(tool_calls=calls(FIX).tool_calls, tokens_in=18000, tokens_out=1000)
    res, _ = run_arm(task, FakeLLM([first, calls(SUBMIT)]), tmp_path)
    assert "limit_stop: tokens" in res.harness_notes
    assert res.stopped_by == "budget" and "doc.owner" in res.diff


def test_an_empty_workspace_at_a_limit_gives_an_empty_diff_and_the_same_note(
        tmp_path: Path) -> None:
    clock = FakeClock()
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=10**6, max_tool_calls=100,
                                                max_wall_s=100))
    llm = FakeLLM([_slow(clock, 500.0, ("read", {"path": "app.py"})), calls(SUBMIT)])
    res, _ = run_arm(task, llm, tmp_path, clock)
    assert res.diff == "" and res.final_report == "" and res.finding_verdict is None
    assert "limit_stop: time" in res.harness_notes  # nothing is invented


def test_a_run_that_submits_has_no_limit_note_even_on_its_last_call(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=10**6, max_tool_calls=2,
                                                max_wall_s=1800))
    res, diag = run_arm(task, FakeLLM([calls(FIX), calls(SUBMIT)]), tmp_path)
    assert res.finding_verdict == "fixed" and res.stopped_by == "submit"
    assert not any(n.startswith("limit_stop") for n in res.harness_notes)
    assert diag.limit_stop is None and '"limit_stop": null' in _notes(res)


def test_the_diagnostics_note_is_always_present_and_the_stop_note_stays(
        tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=10**6, max_tool_calls=1,
                                                max_wall_s=1800))
    res, _ = run_arm(task, FakeLLM([calls(FIX), calls(SUBMIT)]), tmp_path)
    assert sum(1 for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]")) == 1
    assert any(n.startswith("[ARES: the run ended without submit (budget") for n in
               res.harness_notes)


def test_no_budget_text_reaches_the_model(tmp_path: Path) -> None:
    clock = FakeClock()
    task, _ = make_task(tmp_path, budget=Budget(max_tokens=5000, max_tool_calls=3,
                                                max_wall_s=100))
    llm = FakeLLM([calls(("list", {"dir": "."})), _slow(clock, 60.0, FIX),
                   calls(("read", {"path": "app.py"})), calls(SUBMIT)])
    res, _ = run_arm(task, llm, tmp_path, clock)
    assert res.stopped_by == "budget"
    seen: list[str] = []
    for messages, schemas in llm.calls:
        for m in messages:
            seen.append(str(m.get("content", "")))
        seen += [json.dumps(s) for s in schemas]
    blob = "\n".join(seen)
    hits = sorted({m.group(0).lower() for m in BUDGET_TALK.finditer(blob)})
    # the tool schemas, the report and the RoE block mention none of the budget words (the
    # shell tool's per-command "Seconds (at most 120)" is a command timeout, not a run limit)
    assert not hits, hits


def test_the_shared_loop_and_the_frozen_files_are_unchanged() -> None:
    pins = json.loads((REPO_ROOT / "configs/blue/v2/frozen-pins.json").read_text())
    digest = hashlib.sha256((REPO_ROOT / "src/ares/blue/loop.py").read_bytes()).hexdigest()
    assert digest == pins["files"]["src/ares/blue/loop.py"]


def test_limit_stop_kind_is_none_for_a_submission_and_for_a_non_budget_end() -> None:
    usage = Usage(tool_calls=300, wall_s=10.0)
    budget = Budget(max_tokens=10**6, max_tool_calls=300, max_wall_s=1800)
    done = LoopOutcome("budget", None, [], None, None, "tool-call budget exhausted")
    assert limit_stop_kind(done, usage, budget) == "calls"
    quiet = LoopOutcome("no_tool", None, [], None, None, "3 replies")
    assert limit_stop_kind(quiet, Usage(tool_calls=1), budget) is None
