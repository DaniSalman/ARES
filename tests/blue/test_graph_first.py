"""Round-2 tuning, item 5 (2026-11-30): one ``graph_query`` before the first file is read, and the
compact map pre-seeded in the first observation.

Round 1: ``ares-blue-v2`` queried the graph in 6 of its 27 runs (the sweep arm, which names the tool
in its Sweep phase, in 27 of 27). The v2 Localize step now asks for one query (route to sink, the
guards on the path) before any read, ``read``/``read_many`` are refused until it has run (twice at
most, so the gate can never block a run), and the first message carries the repo map, or a route
table when the report names nothing the graph knows. No model."""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import calls, say
from v2fakes import fixture_files, graph_ctx, make_rig, query_tool
from v2kit import REPORT, make_deps, siblings_task, v2cfg
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2_PHASES, V2SweepArm
from ares.blue.config import V2Config, load_v2_config
from ares.blue.loop import FakeLLM
from ares.blue.prompts import ROLE_V2
from ares.blue.tools import toolkit
from ares.blue.tools.graph_first import MAX_REFUSALS, MESSAGE, GateState, graph_first_tools
from ares.blue.tools.read_many import read_many_tool
from ares.blue.tools.repo_map import ROUTE_HEADER, build_route_table
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.cases import REPO_ROOT

SIB = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
READ = ("read", {"path": "routes.py", "end": 5})


def _gated(tmp_path: Path, **kw):  # type: ignore[no-untyped-def]
    rig = make_rig(tmp_path, fixture_files("siblings"))
    diag = V2Diagnostics()
    gq, _cg = query_tool(rig.ctx, diag=diag)
    tools = {**toolkit(rig.ctx), "graph_query": gq,
             "read_many": read_many_tool(rig.ctx, max_items=8, diag=diag)}
    return rig, graph_first_tools(tools, diag, **kw), diag


def _run(rig, tools, name: str, **args):  # type: ignore[no-untyped-def]
    tool = tools[name]
    return tool.invoke(tool.parse(args)).text


def test_read_and_read_many_are_refused_until_a_graph_query_has_run(tmp_path: Path) -> None:
    rig, tools, diag = _gated(tmp_path)
    for name, args in (("read", {"path": "routes.py"}),
                       ("read_many", {"requests": [{"path": "routes.py"}]})):
        with pytest.raises(Exception, match="run one graph_query before you read files") as exc:
            _run(rig, tools, name, **args)
        assert "kind=find" in str(exc.value) and "never findings" in str(exc.value)
    assert diag.graph_gate["refusals"] == 2
    # one query lifts it, for good
    assert "route" in _run(rig, tools, "graph_query", kind="siblings",
                           route="PUT /files/<int:item_id>").lower()
    assert "update_file" in _run(rig, tools, "read", path="routes.py")
    assert "read_many: 1 of 1" in _run(rig, tools, "read_many", requests=[{"path": "routes.py"}])
    assert diag.graph_gate["refusals"] == 2


def test_search_list_and_shell_are_not_gated(tmp_path: Path) -> None:
    rig, tools, diag = _gated(tmp_path)
    assert _run(rig, tools, "search", pattern="x")  # looking around is allowed
    assert _run(rig, tools, "list", dir=".")
    assert _run(rig, tools, "shell", cmd="ls").startswith("exit code")
    assert diag.graph_gate["refusals"] == 0


def test_the_gate_opens_after_two_refusals_so_it_can_never_block_a_run(tmp_path: Path) -> None:
    rig, tools, diag = _gated(tmp_path)
    for _ in range(MAX_REFUSALS):
        with pytest.raises(Exception, match="graph_query"):
            _run(rig, tools, "read", path="routes.py")
    assert "update_file" in _run(rig, tools, "read", path="routes.py")  # the 3rd goes through
    assert diag.graph_gate["refusals"] == MAX_REFUSALS


def test_no_gate_without_a_graph_query_tool(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, {"routes.py": "x = 1\n"})
    tools = toolkit(rig.ctx)
    assert graph_first_tools(tools, V2Diagnostics()) is tools  # graph off or unavailable
    assert "x = 1" in _run(rig, tools, "read", path="routes.py")


def test_the_wrapped_tools_keep_their_schema_and_the_others_stay_the_same_objects(
        tmp_path: Path) -> None:
    rig = make_rig(tmp_path, fixture_files("siblings"))
    diag = V2Diagnostics()
    gq, _cg = query_tool(rig.ctx, diag=diag)
    plain = {**toolkit(rig.ctx), "graph_query": gq}
    tools = graph_first_tools(plain, diag)
    assert tools["read"].schema() == plain["read"].schema() and tools["read"].context is rig.ctx
    assert tools["read"].fn is not plain["read"].fn and tools["read"].name == "read"
    for name in ("search", "list", "shell", "run_tests", "edit", "write", "submit",
                 "graph_query"):
        assert tools[name] is plain[name]
    assert GateState().refusals == 0 and "graph_query" in MESSAGE


# --- the arms -----------------------------------------------------------------------------


def _cfg(**over):  # type: ignore[no-untyped-def]
    return v2cfg(graph_first=True, **over)


def test_the_v2_arm_refuses_a_first_read_and_runs_it_after_one_graph_query(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(READ), calls(SIB), calls(READ), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), _cfg()).remediate(task)
    assert res.stopped_by == "submit"
    msgs = [m["content"] for m in llm.calls[1][0] if m["role"] == "tool"]
    assert msgs[0].startswith("error: refused: run one graph_query before you read files")
    assert "from flask import" in [m["content"] for m in llm.calls[3][0] if m["role"] == "tool"][-1]
    assert res.usage.tool_calls == 4  # the refusal is charged like any call


def test_the_off_switch_leaves_reads_alone(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(READ), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg()).remediate(task)  # graph_first off
    assert res.stopped_by == "submit"
    assert not [m for m in llm.calls[1][0] if m["role"] == "tool"][0]["content"].startswith(
        "error")


def test_the_sweep_arm_gates_reads_in_analyze(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(READ), calls(SIB), calls(READ), say(), say(), say()])
    cfg = v2cfg("ares-blue-v2-sweep", graph_first=True)
    V2SweepArm(make_deps(llm, tmp_path), cfg).remediate(task)
    first = [m["content"] for m in llm.calls[1][0] if m["role"] == "tool"][0]
    assert first.startswith("error: refused: run one graph_query before you read files")


# --- the pre-seeded map --------------------------------------------------------------------


def test_the_first_message_carries_the_repo_map_when_the_report_names_something(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([calls(SUBMIT_V2)])
    V2Arm(make_deps(llm, tmp_path), v2cfg(repo_map=True)).remediate(task)
    first = llm.calls[0][0][1]["content"]
    assert "Repo map (harness-made" in first and ROUTE_HEADER not in first
    assert REPORT in first


def test_a_route_table_is_seeded_when_the_report_names_nothing_the_graph_knows(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path, report="Users can change data that is not theirs.")
    llm = FakeLLM([calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg(repo_map=True)).remediate(task)
    first = llm.calls[0][0][1]["content"]
    assert ROUTE_HEADER in first and "Repo map (harness-made" not in first
    assert "PUT /files/<int:item_id> (routes.py:65) -> update_file (routes.py:67)" in first
    assert "guards: login_required, ownership-check" in first
    assert res.stopped_by == "submit"


def test_the_route_table_is_structure_only_capped_and_total(tmp_path: Path) -> None:
    g = query_tool(graph_ctx(tmp_path, fixture="siblings"))[1].graph
    text = build_route_table(g)
    assert text.startswith(ROUTE_HEADER) and len(text.splitlines()) == 7
    assert "login_required" in text and "owner_id" not in text and "return" not in text
    tiny = build_route_table(g, max_lines=4, max_bytes=400)
    assert len(tiny.splitlines()) <= 4 and len(tiny.encode()) <= 400
    assert tiny.splitlines()[-1].endswith("more route(s): use graph_query find]")
    # no route, or an unavailable graph: nothing
    empty = query_tool(graph_ctx(tmp_path / "e", {"lib.py": "def f():\n    return 1\n"}))[1].graph
    assert build_route_table(empty) == ""
    big = "".join(f"@app.get('/r{i}')\ndef r{i}():\n    return {i}\n\n" for i in range(80))
    g2 = query_tool(graph_ctx(tmp_path / "big", {"m.py": "from flask import Flask\n"
                                                         "app = Flask(__name__)\n" + big}))[1].graph
    capped = build_route_table(g2)
    assert len(capped.splitlines()) <= 30 and len(capped.encode()) <= 2048
    assert "more route(s)" in capped


def test_a_route_table_names_the_anonymous_and_unguarded_routes_plainly(tmp_path: Path) -> None:
    g = query_tool(graph_ctx(tmp_path, fixture="csharp"))[1].graph
    text = build_route_table(g)
    assert "GET /health (Program.cs:4)" in text and "guards: none found" in text
    assert "guards: anonymous" in text


# --- the text and the shipped files ----------------------------------------------------------


def test_the_role_and_the_analyze_phase_ask_for_one_query_first() -> None:
    assert "run one graph_query on the reported route or sink before you read any file" in ROLE_V2
    assert "if graph_query is among your tools" in ROLE_V2
    goal = V2_PHASES["analyze"].goal
    assert goal.startswith("First run one graph_query on the reported route or sink")
    assert "before you read any file" in goal and "never findings" in goal


def test_the_shipped_configs_turn_both_on() -> None:
    assert V2Config.model_validate({"arm": "ares-blue-v2"}).graph_first is True
    for arm in ("ares-blue-v2", "ares-blue-v2-sweep"):
        cfg = load_v2_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml")
        assert cfg.graph_first is True and cfg.repo_map is True
