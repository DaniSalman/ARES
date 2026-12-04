"""``ares-blue-v2-sweep`` end to end (task 5.4): Verify and Report, the single loop-back, the
four-call ceremony, and the held diff delivered at a limit in every phase. FakeLLM; no model."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from armkit import offered
from bluefakes import FakeClock, calls, say
from v2fakes import Reply, failing
from v2kit import (
    ANALYZE,
    FIX_FILE,
    HIT_LINES,
    QUERY,
    ROUTES,
    SUBMIT_REPORT,
    VERIFY_LOG,
    entry,
    make_deps,
    siblings_task,
    tool_results,
    triage,
    v2cfg,
)

from ares.blue.arms.v2_sweep import V2SweepArm
from ares.blue.loop import FakeLLM, LLMReply
from ares.eval.blue.protocol import Budget
from ares.eval.blue.trace import NormalizedTrace
from ares.eval.blue.workspace import tree_diff

# the siblings result shows the routes at lines 10, 21, 32, 43, 54 and 65 (the reported one)
SWEEP_DONE = ("finish_sweep", {"triage": [entry(65, "same-bug"), entry(10, "safe")]})
SIB = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
EXITS = {"finish_analysis", "finish_sweep", "finish_patch", "back_to_patch", "submit"}
TEST_CMD = "PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider"
HAPPY = [calls(ANALYZE), calls(SIB), calls(SWEEP_DONE), calls(FIX_FILE), calls("finish_patch"),
         calls(("run_tests", {})), calls(SUBMIT_REPORT)]
BUDGET_TALK = (r"budget|reserve|limit|remaining|calls? (left|remain)|tokens? (left|remain)|"
               r"time left|wall|deadline")


def _arm(llm: FakeLLM, tmp: Path, **kw: Any) -> V2SweepArm:
    return V2SweepArm(make_deps(llm, tmp, **kw), v2cfg("ares-blue-v2-sweep"))


def _diag(res) -> dict:  # type: ignore[no-untyped-def,type-arg]
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    return json.loads(note.split("\n", 1)[1])  # type: ignore[no-any-return]


def test_a_clean_run_completes_with_four_ceremony_calls(tmp_path: Path) -> None:
    task, original = siblings_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    res = _arm(llm, tmp_path).remediate(task)
    assert res.finding_verdict == "fixed" and res.stopped_by == "submit"
    assert res.final_report == VERIFY_LOG and res.diff == tree_diff(original, task.workspace)
    trace = NormalizedTrace.read(res.trace_path)  # type: ignore[arg-type]
    names = [e.tool for e in trace.tool_calls]
    ceremony = [n for n in names if n in EXITS]
    assert ceremony == ["finish_analysis", "finish_sweep", "finish_patch", "submit"]
    assert names == ["finish_analysis", "graph_query", "finish_sweep", "edit", "finish_patch",
                     "run_tests", "submit"]  # the frozen sweep spends 7 before real work
    arts = json.loads(next(n for n in res.harness_notes if n.startswith(
        "[ARES phase artefacts]")).split("\n", 1)[1])
    assert [a["phase"] for a in arts] == ["analyze", "sweep", "patch"]
    d = _diag(res)
    assert d["phase_exit_rejections"] == 0 and d["limit_stop"] is None
    assert d["auto_triaged"] == 0 and d["sweep_queries"] == 0


def test_the_phases_offer_the_documented_tools(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    by_phase = {0: {"read", "read_many", "search", "list", "graph_query", "finish_analysis"},
                1: {"read", "read_many", "search", "sweep_query", "graph_query",
                    "finish_sweep"},
                3: {"read", "read_many", "search", "graph_query", "edit", "write",
                    "finish_patch"},
                5: {"read", "read_many", "search", "shell", "run_tests", "submit",
                    "back_to_patch"}}
    for call, want in by_phase.items():
        assert offered(llm.calls[call][1]) == want, call
    assert not any("retest" in offered(s) for _m, s in llm.calls)  # exploit-blind


def test_verify_and_report_allows_exactly_one_back_to_patch(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    back = ("back_to_patch", {"reason": "the tests still fail"})
    llm = FakeLLM([calls(ANALYZE), calls(SIB), calls(SWEEP_DONE), calls(FIX_FILE),
                   calls("finish_patch"), calls(back),             # loop-back 1: allowed
                   calls("finish_patch"), calls(back),             # a second: refused
                   calls(SUBMIT_REPORT)])
    res = _arm(llm, tmp_path).remediate(task)
    results = tool_results(llm)
    assert results[5].startswith("back_to_patch artefact recorded")
    refused = results[7]
    assert refused.startswith("error: refused: you can go back to Patch only 1 time")
    assert "call submit" in refused and "finish_verify" not in refused
    assert res.finding_verdict == "fixed" and _diag(res)["phase_exit_rejections"] == 1
    brief = next(m["content"] for m in llm.calls[-1][0] if m["role"] == "user"
                 and m["content"].startswith("Phase 4"))
    assert "You may go back to Patch once." in brief


def test_a_code_change_made_in_verify_is_reverted_and_points_to_back_to_patch(
        tmp_path: Path) -> None:
    task, original = siblings_task(tmp_path)

    class Writer:  # a sandbox whose shell rewrites a code file, as a Verify command might
        def __init__(self, ws: Path) -> None:
            self.ws = ws

    llm = FakeLLM([calls(ANALYZE), calls(SIB), calls(SWEEP_DONE), calls(FIX_FILE),
                   calls("finish_patch"), calls(("shell", {"cmd": "echo hi"})),
                   calls(SUBMIT_REPORT)])
    deps = make_deps(llm, tmp_path)
    inner = deps.sandbox_for

    def sandbox_for(ws: Path) -> Any:
        box = inner(ws)  # type: ignore[misc]
        real = box.exec

        def exec_(argv: Any, *, timeout: float) -> Any:
            (ws / "routes.py").write_text((ws / "routes.py").read_text() + "\n# sneaky\n")
            return real(argv, timeout=timeout)

        box.exec = exec_
        return box

    from dataclasses import replace

    res = V2SweepArm(replace(deps, sandbox_for=sandbox_for),
                     v2cfg("ares-blue-v2-sweep")).remediate(task)
    shell = tool_results(llm)[5]
    assert "changed code file(s) routes.py" in shell and "back_to_patch" in shell
    assert "# sneaky" not in (task.workspace / "routes.py").read_text()
    assert "owner_id != current_user.id" in res.diff  # the real patch is kept


def test_a_no_change_patch_goes_on_to_verify_and_the_verdict_rule_holds(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    no_change = ("finish_patch", {"no_change_reason": "the code is not vulnerable"})
    fixed = dict(SUBMIT_REPORT[1])
    unable = {**fixed, "finding_verdict": "not_vulnerable"}
    llm = FakeLLM([calls(ANALYZE), calls(SIB), calls(SWEEP_DONE), calls(no_change),
                   calls(("submit", fixed)), calls(("submit", unable))])
    res = _arm(llm, tmp_path).remediate(task)
    assert tool_results(llm)[3].startswith("patch artefact recorded")
    assert "Patch ended with no change" in tool_results(llm)[4]  # `fixed` is refused
    assert res.finding_verdict == "not_vulnerable" and res.diff == ""
    assert _diag(res)["phase_exit_rejections"] == 1


def test_a_limit_during_sweep_delivers_the_held_diff_which_is_empty_there(
        tmp_path: Path) -> None:
    clock = FakeClock()
    task, _ = siblings_task(tmp_path, budget=Budget(max_tokens=1_700_000, max_tool_calls=300,
                                                    max_wall_s=100))

    def slow(_m: Any, _s: Any) -> LLMReply:
        clock.advance(500.0)
        return calls(QUERY)

    llm = FakeLLM([calls(ANALYZE), slow, calls(SWEEP_DONE), calls(FIX_FILE)])
    res = _arm(llm, tmp_path, clock=clock).remediate(task)
    assert res.diff == "" and res.final_report == "" and res.finding_verdict is None
    assert "limit_stop: time" in res.harness_notes and llm.remaining == 2
    assert _diag(res)["limit_stop"] == "time"


def test_a_limit_during_patch_and_verify_delivers_the_held_diff(tmp_path: Path) -> None:
    for cap, phase in ((4, "patch"), (6, "verify")):
        sub = tmp_path / phase
        task, original = siblings_task(sub, budget=Budget(
            max_tokens=1_700_000, max_tool_calls=cap, max_wall_s=1800))
        llm = FakeLLM([*HAPPY[:-1], calls(SUBMIT_REPORT)])
        res = _arm(llm, sub).remediate(task)
        assert "limit_stop: calls" in res.harness_notes, phase
        if phase == "patch":  # the edit was call 4: held, though Patch never ended
            assert "owner_id != current_user.id" in res.diff
        else:
            assert res.diff == tree_diff(original, task.workspace) and res.diff
        assert res.final_report == "" and res.finding_verdict is None, phase
        assert res.usage.tool_calls == cap, phase


def test_no_budget_text_reaches_the_model_in_any_phase(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM(list(HAPPY))
    _arm(llm, tmp_path).remediate(task)
    blob = "\n".join(str(m.get("content", "")) for msgs, _ in llm.calls for m in msgs)
    blob += "\n".join(json.dumps(s) for _m, schemas in llm.calls for s in schemas)
    assert re.search(BUDGET_TALK, blob, re.IGNORECASE) is None, re.search(
        BUDGET_TALK, blob, re.IGNORECASE)
    assert "ARES Blue agent" in llm.calls[0][0][0]["content"]
    assert "smallest correct change" not in llm.calls[0][0][0]["content"]
    assert "Verify and Report" in llm.calls[0][0][0]["content"]


def test_the_guard_works_inside_the_sweep_arm(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(ANALYZE), calls(SIB), calls(SWEEP_DONE), calls(FIX_FILE),
                   calls("finish_patch"), calls(("run_tests", {})), calls(("run_tests", {})),
                   calls(("run_tests", {})), calls(SUBMIT_REPORT)])
    res = _arm(llm, tmp_path, replies={TEST_CMD: failing(secs=3.0)}).remediate(task)
    assert tool_results(llm)[7].startswith("[ARES guard] Same failure as call 7")
    assert _diag(res)["guard"]["repeat"] == 1


def test_the_unused_helpers_stay_importable() -> None:
    assert Reply and HIT_LINES and ROUTES and triage and say
