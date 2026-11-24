"""``ares-blue-phased`` (tasks 4.2a, 4.2b): phase gating, artefact schemas, loop-backs.

Spec "Candidate arms", scenario "Phase gating": in Localize the edit tools are
unavailable, and the phase cannot end without at least one schema-valid sink
hypothesis. Scripted FakeLLM only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from armkit import FIX, SUBMIT, TracerSpy, make_task, offered
from bluefakes import calls, say

from ares.blue.arms import ArmDeps
from ares.blue.arms.phased import PhasedArm
from ares.blue.loop import FakeLLM, LLMReply, tool_call
from ares.eval.blue.protocol import BASE_TOOLS, BlueSystem, Budget
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

SINK = {"file": "app.py", "symbol": "get", "evidence": "no owner check"}
LOCALIZE = ("finish_localize", {"sink_hypotheses": [SINK]})
ROOT = ("finish_root_cause", {"invariant": "only the owner reads a doc",
                              "pattern": "return doc without an owner check"})
VERIFY = ("finish_verify", {"verify_log": "tests pass"})
BACK = ("back_to_patch", {"reason": "still leaks"})
HAPPY = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(VERIFY),
         calls(SUBMIT)]


def _arm(llm: FakeLLM, tmp: Path, **kw: Any) -> PhasedArm:
    return PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces"), **kw)


def test_phased_is_a_blue_system(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-phased"


def test_phase_gating_localize_offers_no_edit_and_needs_a_valid_hypothesis(
    tmp_path: Path,
) -> None:
    """Spec scenario "Phase gating"."""
    task, original = make_task(tmp_path)
    script = [
        calls(FIX),                                                 # not offered here
        calls(("finish_localize", {"sink_hypotheses": []})),        # < 1 hypothesis
        calls(("finish_localize", {"sink_hypotheses": [{"file": "app.py"}]})),  # no schema
        calls(("finish_localize", {"sink_hypotheses": [{**SINK, "file": "nope.py"}]})),
        calls(("finish_root_cause", ROOT[1])),                      # not this phase's exit
        calls(LOCALIZE),                                            # valid: phase ends
        say(), say(), say(),                                        # then stop (no_tool)
    ]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    localize_calls = llm.calls[:6]
    for _messages, schemas in localize_calls:
        names = offered(schemas)
        assert names == {"read", "search", "list", "finish_localize"}
        assert not names & {"edit", "write", "shell", "run_tests", "submit"}
    results = [m["content"] for m in llm.calls[6][0] if m["role"] == "tool"]
    assert "not available" in results[0]
    assert "sink_hypotheses" in results[1] and "at least 1" in results[1]
    assert "invalid arguments" in results[2]
    assert "nope.py" in results[3] and "not found" in results[3]
    assert "not available" in results[4]
    assert results[5].startswith("localize artefact recorded")
    assert offered(llm.calls[6][1]) == {"read", "search", "finish_root_cause"}
    assert (task.workspace / "app.py").read_text() == (original / "app.py").read_text()
    assert res.diff == "" and res.finding_verdict is None and "no_tool" in res.harness_notes[0]


def test_happy_path_records_every_artefact(tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    spy = TracerSpy(monkeypatch)
    task, original = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed" and res.diff == tree_diff(original, task.workspace)
    assert "[ARES" not in res.final_report  # M3-0: harness notes are kept apart
    note = next(n for n in res.harness_notes if n.startswith("[ARES phase artefacts]"))
    report = json.loads(note.split("[ARES phase artefacts]\n", 1)[1])
    assert [a["phase"] for a in report] == ["localize", "root_cause", "patch", "verify"]
    assert report[0]["artefact"]["sink_hypotheses"] == [SINK]
    assert report[1]["artefact"]["invariant"] == "only the owner reads a doc"
    span = spy.tool_attrs("finish_localize")[0]
    assert span["ares.phase"] == "localize"
    assert json.loads(span["ares.artefact"])["sink_hypotheses"] == [SINK]
    assert spy.tool_attrs("finish_root_cause")[0]["ares.phase"] == "root_cause"
    # per-phase tool subsets
    assert offered(llm.calls[2][1]) == {"read", "search", "edit", "write", "finish_patch"}
    assert offered(llm.calls[4][1]) == {"read", "search", "shell", "run_tests",
                                        "finish_verify", "back_to_patch"}
    assert offered(llm.calls[5][1]) == {"submit"}
    assert res.trace_path is not None
    tools = [e.tool for e in NormalizedTrace.read(res.trace_path).tool_calls]
    assert tools == ["finish_localize", "finish_root_cause", "edit", "finish_patch",
                     "finish_verify", "submit"]


def test_an_empty_diff_blocks_the_patch_exit(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls("finish_patch"), calls(FIX),
              calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    refused = [m["content"] for m in llm.calls[3][0] if m["role"] == "tool"][-1]
    assert "refused" in refused and "diff is empty" in refused
    assert res.finding_verdict == "fixed" and "doc.owner" in res.diff


def test_loop_back_limit(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"),
              calls(BACK), calls("finish_patch"),     # loop-back 1
              calls(BACK), calls("finish_patch"),     # loop-back 2
              calls(BACK),                            # refused: limit reached
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path, max_loopbacks=2).remediate(task)
    assert res.finding_verdict == "fixed"
    last = [m["content"] for m in llm.calls[9][0] if m["role"] == "tool"][-1]
    assert "loop-back limit (2)" in last
    briefs = [m["content"] for m in llm.calls[-1][0]
              if m["role"] == "user" and m["content"].startswith("Phase")]
    assert [b.split(".")[0] for b in briefs] == [
        "Phase 1: Localize", "Phase 2: Root-cause", "Phase 3: Patch", "Phase 4: Verify",
        "Phase 5: Patch", "Phase 6: Verify", "Phase 7: Patch", "Phase 8: Verify",
        "Phase 9: Report"]
    assert "Loop-backs to Patch left: 0" in briefs[7]


def test_zero_loopbacks_refuses_every_back(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(BACK),
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    _arm(llm, tmp_path, max_loopbacks=0).remediate(task)
    assert "loop-back limit (0)" in llm.calls[5][0][-1]["content"]
    with pytest.raises(ValueError):
        _arm(llm, tmp_path, max_loopbacks=3)


def test_one_shared_history_with_unique_tool_ids(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)

    def dup(name: str, args: dict[str, Any] | None = None) -> LLMReply:
        return LLMReply(tool_calls=[tool_call(name, args, id="dup")], tokens_in=5,
                        tokens_out=5)

    script = [dup(*LOCALIZE), dup(*ROOT), dup(*FIX), dup("finish_patch"), dup(*VERIFY),
              dup(*SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed"
    final = llm.calls[-1][0]
    ids = [tc["id"] for m in final if m["role"] == "assistant" for tc in m["tool_calls"]]
    assert len(ids) == 5 and len(set(ids)) == 5
    # each phase saw everything before it: the history only grows
    for (prev, _), (nxt, _) in zip(llm.calls, llm.calls[1:], strict=False):
        assert nxt[: len(prev)] == prev


def test_budget_exhaustion_in_a_phase_keeps_the_current_diff(tmp_path: Path) -> None:
    budget = Budget(max_tokens=500_000, max_tool_calls=4, max_wall_s=3600)
    task, original = make_task(tmp_path, budget=budget)
    script = [calls(LOCALIZE), calls(ROOT), calls(FIX), calls("finish_patch"), calls(VERIFY)]
    res = _arm(FakeLLM(script), tmp_path).remediate(task)
    assert res.budget_exhausted is True and res.finding_verdict is None
    assert res.diff == tree_diff(original, task.workspace) and "doc.owner" in res.diff
    assert res.usage.within(budget)


def test_code_graph_is_never_offered(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    assert all("code_graph" not in offered(s) for _m, s in llm.calls)
    task2, _ = make_task(tmp_path / "b", tools=BASE_TOOLS | {"code_graph"})
    with pytest.raises(ValueError, match="code_graph"):
        _arm(FakeLLM(list(HAPPY)), tmp_path).remediate(task2)


def test_retest_is_offered_only_in_verify(tmp_path: Path) -> None:
    from bluefakes import FakeRetest

    task, _ = make_task(tmp_path, tools=BASE_TOOLS | {"retest"})
    llm = FakeLLM(list(HAPPY))
    PhasedArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp_path / "t",
                      retest_for=lambda _t: FakeRetest())).remediate(task)
    with_retest = [i for i, (_m, s) in enumerate(llm.calls) if "retest" in offered(s)]
    assert with_retest == [4]


def test_system_prompt_does_not_contradict_the_phase_exits(tmp_path: Path) -> None:
    from ares.blue.prompts import PHASED_SUBMIT_INSTRUCTION, SUBMIT_INSTRUCTION

    task, _ = make_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    system = llm.calls[0][0][0]["content"]
    assert system.endswith(PHASED_SUBMIT_INSTRUCTION) and SUBMIT_INSTRUCTION not in system
    assert "Localize -> Root-cause -> Patch -> Verify -> Report" in system
    assert all(m[0]["content"] == system for m, _s in llm.calls)  # one system prompt
