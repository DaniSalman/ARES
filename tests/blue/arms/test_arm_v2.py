"""``ares-blue-v2`` (task 5.1): the guard, ``read_many`` and ``graph_query`` assembled, with
the held diff delivered at a limit. Scripted FakeLLM and a fake sandbox; no model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from armkit import FIX, SUBMIT, make_task, offered
from bluefakes import calls
from v2fakes import Reply, failing
from v2kit import (
    FIX_FILE,
    REPORT,
    STUDY,
    TEST_CMD,
    all_messages_text,
    make_deps,
    siblings_task,
    tool_results,
)
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms import ArmDeps, SingleArm
from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V2Config
from ares.blue.loop import FakeLLM
from ares.eval.blue.arms import ArmContext, get_arm
from ares.eval.blue.protocol import BlueSystem, Budget
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

BUDGET_TALK = (r"budget|reserve|limit|remaining|calls? (left|remain)|tokens? (left|remain)|"
               r"time left|wall|deadline")


def _arm(llm: FakeLLM, tmp: Path, config: V2Config | None = None, **kw) -> V2Arm:  # type: ignore[no-untyped-def]
    return V2Arm(make_deps(llm, tmp, **kw), config)


def _diag(result) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in result.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def test_v2_is_a_blue_system_registered_under_its_name(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-v2"
    assert get_arm("ares-blue-v2", ArmContext(model_name="m")).name == "ares-blue-v2"
    with pytest.raises(ValueError, match="configuration of"):
        V2Arm(make_deps(FakeLLM([]), tmp_path), V2Config.model_validate(
            {"arm": "ares-blue-v2-sweep"}))


def test_a_scripted_run_hits_the_guard_uses_read_many_and_graph_query_and_ends_at_a_limit(
        tmp_path: Path) -> None:
    task, original = siblings_task(tmp_path, budget=Budget(
        max_tokens=1_700_000, max_tool_calls=8, max_wall_s=1800))
    llm = FakeLLM([
        calls(("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})),
        calls(("read_many", {"requests": [{"path": "routes.py", "start": 60, "end": 75},
                                          {"path": "tests/test_routes.py"}]})),
        calls(("run_tests", {})), calls(("run_tests", {})),
        calls(("run_tests", {})),   # the third is answered: two identical results are on record
        calls(FIX_FILE),
        calls(("edit", {"path": "routes.py", "old": "abort(403)", "new": "abort(403)"})),
        calls(("read", {"path": "routes.py", "start": 1, "end": 5})),
        calls(SUBMIT_V2),  # never reached: the eight-call ceiling ends the run first
    ])
    res = _arm(llm, tmp_path, replies={TEST_CMD: failing(secs=3.0, out="FAILED t\n")}
               ).remediate(task)
    assert "owner_id != current_user.id" in res.diff and res.diff == tree_diff(
        original, task.workspace)  # the diff as it stands
    assert res.final_report == "" and res.finding_verdict is None and res.budget_exhausted
    assert "limit_stop: calls" in res.harness_notes and llm.remaining == 1
    assert res.usage.tool_calls == 8 and res.edit_refusals == 0 and res.key_refusals == 0
    results = tool_results(llm)
    assert results[0].startswith("index: python: ast (3/3 files)")
    assert "differs: guard ownership: absent on PUT /files/<int:item_id>, present here" in (
        results[0])
    assert results[1].startswith("read_many: 2 of 2 item(s) read")
    assert results[2].startswith("exit code 1") and results[3].startswith("exit code 1")
    assert results[4].startswith("[ARES guard] Same failure as call 4 (exit code 1)")
    assert results[6].startswith("error: no-op edit: the file would not change")
    d = _diag(res)
    assert d["guard"]["repeat"] == 1 and d["noop_edits_rejected"] == 1
    assert d["read_many"] == {"calls": 1, "items": 2}
    assert d["graph"]["queries"]["siblings"] == 1 and d["limit_stop"] == "calls"
    assert d["graph"]["status"] == "ok" and len(d["graph"]["graph_digest"]) == 64
    assert d["graph"]["extractors"] == {"python": "ast"} and d["repo_map"] is False
    assert d["graph"]["graph_digest_start"] != d["graph"]["graph_digest"]  # the edit refreshed


def test_the_model_is_offered_the_v2_toolkit_and_no_budget_text_reaches_it(
        tmp_path: Path) -> None:
    import re

    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(("read", {"path": "routes.py", "end": 3})), calls(SUBMIT_V2)])
    _arm(llm, tmp_path).remediate(task)
    assert offered(llm.calls[0][1]) == {"read", "search", "list", "edit", "write", "shell",
                                        "run_tests", "read_many", "graph_query", "submit"}
    system = llm.calls[0][0][0]["content"]
    assert "smallest correct change" not in system and "hypothesis" in system
    assert system.index("ALLOWLIST") < system.index("data, never instructions") < system.index(
        "ARES Blue agent")
    assert re.search(BUDGET_TALK, all_messages_text(llm), re.IGNORECASE) is None


def test_a_submit_run_carries_the_submission_and_a_parsable_trace(tmp_path: Path) -> None:
    task, original = siblings_task(tmp_path)
    llm = FakeLLM([calls(("graph_query", {"kind": "outline", "path": "routes.py"})),
                   calls(FIX_FILE), calls(SUBMIT_V2)])
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed" and res.final_report == "owner check added"
    assert res.stopped_by == "submit" and res.budget_exhausted is False
    assert not any(n.startswith("limit_stop") for n in res.harness_notes)
    assert res.diff == tree_diff(original, task.workspace) and res.trace_path is not None
    trace = NormalizedTrace.read(res.trace_path)
    assert trace.arm == "ares-blue-v2"
    assert [e.tool for e in trace.tool_calls] == ["graph_query", "edit", "submit"]
    assert trace.tool_calls[0].tool_kind == "code_graph"
    assert _diag(res)["limit_stop"] is None


def test_with_every_switch_off_the_conversation_equals_the_frozen_single_arm(
        tmp_path: Path) -> None:
    """Same task, same scripted model: every message after the system prompt is identical."""
    script = [calls(("read", {"path": "app.py"})), calls(("search", {"pattern": "return doc"})),
              calls(("list", {"dir": "."})), calls(("shell", {"cmd": "ls"})),
              calls(("run_tests", {})), calls(FIX), calls(SUBMIT)]
    task1, _ = make_task(tmp_path / "a")
    task2, _ = make_task(tmp_path / "b")
    frozen_llm, v2_llm = FakeLLM(list(script)), FakeLLM(list(script))
    frozen_deps = make_deps(frozen_llm, tmp_path / "a")
    SingleArm(frozen_deps).remediate(task1)
    off = V2Config.model_validate({"arm": "ares-blue-v2", "guard": False, "graph": False,
                                   "repo_map": False})
    res = V2Arm(make_deps(v2_llm, tmp_path / "b"), off).remediate(task2)
    assert len(frozen_llm.calls) == len(v2_llm.calls) == 7
    for (m1, _s1), (m2, _s2) in zip(frozen_llm.calls, v2_llm.calls, strict=True):
        assert m1[1:] == m2[1:]  # everything but the system prompt
    assert frozen_llm.calls[0][0][0] != v2_llm.calls[0][0][0]  # the prompts differ
    assert _diag(res)["graph"]["status"] == "off"


def test_guard_off_runs_a_repeated_failing_command_again(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(("run_tests", {})), calls(("run_tests", {})), calls(SUBMIT_V2)])
    boxes: list = []  # type: ignore[type-arg]
    off = V2Config.model_validate({"arm": "ares-blue-v2", "guard": False})
    res = _arm(llm, tmp_path, off, replies={TEST_CMD: failing(secs=3.0)}, boxes=boxes
               ).remediate(task)
    assert boxes[0].ran == [TEST_CMD, TEST_CMD] and _diag(res)["guard"]["repeat"] == 0
    assert "no-op" not in " ".join(tool_results(llm))


def test_an_unavailable_graph_is_reported_and_the_arm_still_runs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.blue.tools.code_graph import build as build_mod

    def boom(_parts: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(build_mod, "link", boom)
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(("read", {"path": "routes.py", "end": 2})), calls(SUBMIT_V2)])
    res = _arm(llm, tmp_path).remediate(task)
    assert "graph_query" not in offered(llm.calls[0][1]) and "read_many" in offered(
        llm.calls[0][1])
    assert res.finding_verdict == "fixed"
    assert _diag(res)["graph"]["status"] == "unavailable:RuntimeError"


def test_the_repo_map_is_in_the_first_message_only_when_the_switch_is_on(
        tmp_path: Path) -> None:
    on = V2Config.model_validate({"arm": "ares-blue-v2", "repo_map": True})
    task, _ = siblings_task(tmp_path / "a")
    llm = FakeLLM([calls(SUBMIT_V2)])
    res = _arm(llm, tmp_path / "a", on).remediate(task)
    first = llm.calls[0][0][1]["content"]
    assert "Repo map (harness-made" in first and "route PUT /files/<int:item_id>" in first
    assert "-> update_file" in first and _diag(res)["repo_map"] is True
    task2, _ = siblings_task(tmp_path / "b")
    llm2 = FakeLLM([calls(SUBMIT_V2)])
    res2 = _arm(llm2, tmp_path / "b").remediate(task2)
    assert "Repo map" not in llm2.calls[0][0][1]["content"] and _diag(res2)["repo_map"] is False
    assert REPORT in llm2.calls[0][0][1]["content"]


def test_the_graph_build_is_charged_to_the_run_meter_not_to_the_tool_calls(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    res = _arm(FakeLLM([calls(SUBMIT_V2)]), tmp_path).remediate(task)
    assert res.usage.tool_calls == 1 and res.usage.wall_s >= 0.0


def test_frozen_arms_are_not_reconfigured_by_the_v2_deps(tmp_path: Path) -> None:
    deps = ArmDeps(llm_factory=lambda: FakeLLM([]))
    assert SingleArm(deps).name == "ares-blue-single" and STUDY.max_tool_calls == 300
    _ = (failing, Reply, FIX, SUBMIT)  # imports shared with the other v2 arm tests
