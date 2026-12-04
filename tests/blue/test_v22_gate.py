"""Blue v2.2, root cause 3 (2026-12-04): the graph-first gate lets ONE search over the report's own
words through before the first ``graph_query``, then enforces as before.

v2 refused ``read`` and ``read_many`` until a ``graph_query`` had run and told the agent to query
the reported route or sink, so a report that names no route or sink skipped its symptom search. With
``graph_first_lexical`` (v2.2 configs; ``lexical_search=True`` here) the first ``search`` passes, a
second ``search``, ``read`` and ``read_many`` are refused until one ``graph_query`` has run (same
two-refusal bound), and the refusal text says whether the one search is still available. The default
gate is the round-3 one, byte for byte. No model."""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import calls
from v2fakes import fixture_files, make_rig, query_tool
from v2kit import SUBMIT as SUBMIT_V2
from v2kit import make_deps, siblings_task

from ares.blue.arms.v22 import V22Arm
from ares.blue.arms.v22_sweep import V22SweepArm
from ares.blue.config import V22Config
from ares.blue.loop import FakeLLM
from ares.blue.tools import toolkit
from ares.blue.tools.graph_first import (
    MAX_REFUSALS,
    MESSAGE,
    MESSAGE_LEXICAL_FIRST,
    MESSAGE_LEXICAL_USED,
    graph_first_tools,
)
from ares.blue.tools.read_many import read_many_tool
from ares.blue.tools.v2_diag import V2Diagnostics

SIB = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
READ = ("read", {"path": "routes.py", "end": 5})
SEARCH = ("search", {"pattern": "update_file"})


def _gated(tmp_path: Path, **kw):  # type: ignore[no-untyped-def]
    rig = make_rig(tmp_path, fixture_files("siblings"))
    diag = V2Diagnostics()
    gq, _cg = query_tool(rig.ctx, diag=diag)
    tools = {**toolkit(rig.ctx), "graph_query": gq,
             "read_many": read_many_tool(rig.ctx, max_items=8, diag=diag)}
    return rig, graph_first_tools(tools, diag, **kw), diag


def _run(tools, name: str, **args):  # type: ignore[no-untyped-def]
    tool = tools[name]
    return tool.invoke(tool.parse(args)).text


def test_one_search_passes_then_a_second_search_and_a_read_are_refused(tmp_path: Path) -> None:
    _rig, tools, diag = _gated(tmp_path, lexical_search=True)
    assert "update_file" in _run(tools, "search", pattern="update_file")  # the one search
    assert diag.graph_gate == {"refusals": 0, "lexical_searches": 1}
    assert MAX_REFUSALS == 2  # the bound is shared by search and the reads
    for name, args in (("search", {"pattern": "update_file"}), ("read", {"path": "routes.py"})):
        with pytest.raises(Exception, match="your one search is used") as exc:
            _run(tools, name, **args)
        assert MESSAGE_LEXICAL_USED in str(exc.value)
    assert diag.graph_gate == {"refusals": MAX_REFUSALS, "lexical_searches": 1}
    assert "read_many: 1 of 1" in _run(tools, "read_many", requests=[{"path": "routes.py"}])


def test_one_graph_query_lifts_the_gate_for_good_search_included(tmp_path: Path) -> None:
    _rig, tools, diag = _gated(tmp_path, lexical_search=True)
    _run(tools, "search", pattern="update_file")
    with pytest.raises(Exception, match="graph_query"):
        _run(tools, "read", path="routes.py")
    assert "route" in _run(tools, "graph_query", kind="siblings",
                           route="PUT /files/<int:item_id>").lower()
    assert "update_file" in _run(tools, "read", path="routes.py")
    assert "read_many: 1 of 1" in _run(tools, "read_many", requests=[{"path": "routes.py"}])
    assert "update_file" in _run(tools, "search", pattern="update_file")  # search is free again
    assert diag.graph_gate["refusals"] == 1


def test_a_read_before_the_search_is_refused_and_says_the_one_search_is_available(
        tmp_path: Path) -> None:
    _rig, tools, diag = _gated(tmp_path, lexical_search=True)
    with pytest.raises(Exception, match="ONE search over the report's own words") as exc:
        _run(tools, "read", path="routes.py")
    assert MESSAGE_LEXICAL_FIRST in str(exc.value) and "graph_query" in str(exc.value)
    assert "lexical_searches" not in diag.graph_gate  # the search has not been used
    assert "update_file" in _run(tools, "search", pattern="update_file")  # and it still passes
    assert diag.graph_gate["lexical_searches"] == 1


def test_read_many_is_gated_in_lexical_mode_too(tmp_path: Path) -> None:
    _rig, tools, diag = _gated(tmp_path, lexical_search=True)
    with pytest.raises(Exception, match="ONE search over the report's own words"):
        _run(tools, "read_many", requests=[{"path": "routes.py"}])
    assert diag.graph_gate == {"refusals": 1}


def test_the_gate_still_opens_after_the_refusal_bound_so_it_never_blocks_a_run(
        tmp_path: Path) -> None:
    _rig, tools, diag = _gated(tmp_path, lexical_search=True)
    _run(tools, "search", pattern="update_file")
    for _ in range(MAX_REFUSALS):
        with pytest.raises(Exception, match="graph_query"):
            _run(tools, "read", path="routes.py")
    assert "update_file" in _run(tools, "read", path="routes.py")  # the 3rd goes through
    assert "update_file" in _run(tools, "search", pattern="update_file")
    assert diag.graph_gate["refusals"] == MAX_REFUSALS


def test_a_failed_first_search_still_uses_the_one_allowance(tmp_path: Path) -> None:
    _rig, tools, _diag = _gated(tmp_path, lexical_search=True)
    with pytest.raises(Exception):  # noqa: B017  (an invalid regex is the tool's own error)
        _run(tools, "search", pattern="(")
    with pytest.raises(Exception, match="your one search is used"):
        _run(tools, "search", pattern="update_file")


def test_the_default_gate_is_the_round_3_gate(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, fixture_files("siblings"))
    diag = V2Diagnostics()
    gq, _cg = query_tool(rig.ctx, diag=diag)
    plain = {**toolkit(rig.ctx), "graph_query": gq}
    tools = graph_first_tools(plain, diag)  # lexical_search off (the default)
    assert tools["search"] is plain["search"]  # never gated
    for _ in range(3):
        assert "update_file" in _run(tools, "search", pattern="update_file")
    with pytest.raises(Exception, match="run one graph_query before you read files") as exc:
        _run(tools, "read", path="routes.py")
    assert MESSAGE in str(exc.value) and MESSAGE_LEXICAL_FIRST not in str(exc.value)
    assert diag.graph_gate == {"refusals": 1}  # no lexical key in a round-3 run


def test_the_wrapped_search_keeps_its_schema_and_the_others_stay_the_same_objects(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, fixture_files("siblings"))
    diag = V2Diagnostics()
    gq, _cg = query_tool(rig.ctx, diag=diag)
    plain = {**toolkit(rig.ctx), "graph_query": gq}
    tools = graph_first_tools(plain, diag, lexical_search=True)
    for name in ("search", "read"):
        assert tools[name].schema() == plain[name].schema() and tools[name].name == name
        assert tools[name].context is rig.ctx and tools[name].fn is not plain[name].fn
    for name in ("list", "shell", "run_tests", "edit", "write", "submit", "graph_query"):
        assert tools[name] is plain[name]


def test_no_gate_without_a_graph_query_tool_in_lexical_mode_either(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, {"routes.py": "x = 1\n"})
    tools = toolkit(rig.ctx)
    assert graph_first_tools(tools, V2Diagnostics(), lexical_search=True) is tools


# --- the arms -------------------------------------------------------------------------------


def _cfg(arm: str = "ares-blue-v22", **over):  # type: ignore[no-untyped-def]
    return V22Config.model_validate({"arm": arm, "repo_map": False, "no_progress_nudge": 0,
                                     **over})


def _tool_msgs(llm: FakeLLM, call: int) -> list[str]:
    return [m["content"] for m in llm.calls[call][0] if m["role"] == "tool"]


def test_the_v22_arm_runs_search_then_refuses_a_read_then_a_graph_query_then_reads(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path, report="Users can change data that is not theirs.")
    llm = FakeLLM([calls(SEARCH), calls(READ), calls(SIB), calls(READ), calls(SUBMIT_V2)])
    res = V22Arm(make_deps(llm, tmp_path), _cfg()).remediate(task)
    assert res.stopped_by == "submit"
    assert "update_file" in _tool_msgs(llm, 1)[0]  # the one search ran
    assert _tool_msgs(llm, 2)[-1].startswith("error: refused: your one search is used")
    assert "from flask import" in _tool_msgs(llm, 4)[-1]  # the read after the graph_query
    assert res.usage.tool_calls == 5
    import json

    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    gate = json.loads(note.split("\n", 1)[1])["tuning"]["graph_gate"]
    assert gate == {"refusals": 1, "lexical_searches": 1}


def test_the_v22_arm_with_the_switch_off_is_the_round_3_gate(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(READ), calls(SIB), calls(READ), calls(SUBMIT_V2)])
    V22Arm(make_deps(llm, tmp_path), _cfg(graph_first_lexical=False)).remediate(task)
    assert _tool_msgs(llm, 1)[0].startswith(
        "error: refused: run one graph_query before you read files")


def test_the_v22_sweep_arm_lets_one_search_through_in_analyze(tmp_path: Path) -> None:
    from bluefakes import say

    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(SEARCH), calls(READ), say(), say(), say()])
    V22SweepArm(make_deps(llm, tmp_path), _cfg("ares-blue-v22-sweep")).remediate(task)
    assert "update_file" in _tool_msgs(llm, 1)[0]
    assert _tool_msgs(llm, 2)[-1].startswith("error: refused: your one search is used")
