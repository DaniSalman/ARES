"""``graph_query`` in Blue v2.1 (changes F1a and F2): the ``sinks`` kind, ``siblings`` that
degrades to a result instead of an error, and the authn-only note of ``unguarded_routes``. The
round-3 tool (``v21=False``) is unchanged: its schema, its answers and its error."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from dispatch_fixtures import JS_SERVER, PY_SERVER
from pydantic import ValidationError
from v2fakes import fixture_files, graph_ctx, q

from ares.blue.loop import ToolError
from ares.blue.tools.code_graph.build import CodeGraph
from ares.blue.tools.graph_query import (
    DESCRIPTION,
    DESCRIPTION_V21,
    GraphQueryArgs,
    GraphQueryArgsV21,
    graph_query_tool,
)
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import ProtectedPath


def _tool(tmp_path: Path, files: dict[str, str], *, v21: bool = True, dispatch: bool = True,
          diag: V2Diagnostics | None = None):  # type: ignore[no-untyped-def]
    ctx = graph_ctx(tmp_path, files)
    cg = CodeGraph(ctx, dispatch=dispatch)
    cg.build()
    return graph_query_tool(ctx, cg, diag, v21=v21)


# --- the round-3 tool is untouched --------------------------------------------------------------


def test_the_default_tool_has_the_round_3_schema_description_and_error(tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER}, v21=False, dispatch=False)
    assert tool.args_model is GraphQueryArgs and tool.description == DESCRIPTION
    assert "sinks" not in json.dumps(GraphQueryArgs.model_json_schema())
    with pytest.raises(ValidationError):
        tool.parse({"kind": "sinks"})
    with pytest.raises(ToolError, match="no node named"):
        q(tool, kind="siblings", route="GET /missing")
    out = q(tool, kind="unguarded_routes", sink="run_job").text
    assert "(no rows)" in out and "authn guard only" not in out


def test_the_v21_tool_adds_the_kind_and_its_argument_only() -> None:
    old = GraphQueryArgs.model_json_schema()["properties"]
    new = GraphQueryArgsV21.model_json_schema()["properties"]
    assert set(new) - set(old) == {"sink_class"}
    assert "sinks" in new["kind"]["enum"] and set(old["kind"]["enum"]) < set(new["kind"]["enum"])
    assert "sinks" in DESCRIPTION_V21 and "NOT a finding" in DESCRIPTION_V21


# --- sinks --------------------------------------------------------------------------------------


def test_sinks_lists_the_dangerous_calls_with_their_routes_and_says_it_is_not_a_finding(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path, {"app.py": PY_SERVER}), kind="sinks")
    text = out.text
    assert text.startswith("index: python: ast (1/1 files)")
    assert "not findings" in text and "command-exec 1" in text
    assert "access-check call(s) not listed here" in text and "sink[access-check]" not in text
    assert "app.py:" in text and "sink[command-exec]  subprocess.run  in run_job" in text
    assert "sink[file-path]  open  in do_GET[GET /files/*]  <- routes: GET /files/*" in text
    assert "sink[sql]  db.execute  in save_note  <- routes: " in text
    assert "module-level code" in text and "subprocess|os\\.system" in text  # grep hints
    shown = {(d["path"], d["line"]) for d in out.data}
    assert shown and all(p == "app.py" for p, _ in shown)  # the sweep may triage these rows


def test_sinks_filters_and_validates(tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER})
    only = q(tool, kind="sinks", sink_class="sql").text
    assert "sink[sql]" in only and "sink[command-exec]" not in only
    assert "module-level code" not in only  # the hints are for the unfiltered call
    with pytest.raises(ToolError, match="sink_class must be one of"):
        q(tool, kind="sinks", sink_class="rce")
    assert "(no rows)" in q(tool, kind="sinks", path="nowhere").text
    with pytest.raises(ToolError):
        q(tool, kind="sinks", path="../../etc")  # confinement, like every path argument


def test_sinks_on_an_app_with_no_route_still_lists_them_without_a_route(tmp_path: Path) -> None:
    src = "import subprocess\n\n\ndef task(c):\n    return subprocess.run(c, shell=True)\n"
    text = q(_tool(tmp_path, {"job.py": src}), kind="sinks").text
    assert "0 in functions a route reaches, 1 with no route found above them" in text
    assert "<- no route found" in text


def test_one_noisy_class_does_not_hide_the_others(tmp_path: Path) -> None:
    many = "".join(f"def f{i}(p):\n    return open(p)\n\n\n" for i in range(80))
    src = many + "def go(c):\n    import subprocess\n    return subprocess.run(c)\n"
    text = q(_tool(tmp_path, {"m.py": src}), kind="sinks", max_rows=10).text
    assert "sink[command-exec]" in text and "showing 20 of 81" in text
    assert text.count("sink[file-path]") < 80


def test_a_sink_in_a_protected_path_is_marked(tmp_path: Path) -> None:
    ctx = graph_ctx(tmp_path, {"app.py": PY_SERVER}, protected=[ProtectedPath(path="app.py")])
    cg = CodeGraph(ctx, dispatch=True)
    cg.build()
    text = q(graph_query_tool(ctx, cg, v21=True), kind="sinks").text
    assert "sink[" in text  # the rows carry no code; the protected mark is on node rows
    assert q(graph_query_tool(ctx, cg, v21=True), kind="find", name="run_job").text.endswith(
        "[protected]")


def test_the_query_is_counted_in_the_diagnostics_without_changing_the_round_3_keys(
        tmp_path: Path) -> None:
    diag = V2Diagnostics()
    before = set(diag.as_dict()["graph"]["queries"])
    q(_tool(tmp_path, {"app.py": PY_SERVER}, diag=diag), kind="sinks")
    assert diag.as_dict()["graph"]["queries"]["sinks"] == 1
    assert before == {"find", "neighbors", "routes_touching", "unguarded_routes", "siblings",
                      "outline"}  # a run that never asks for sinks has the old note


# --- siblings degrades -----------------------------------------------------------------------


def test_siblings_of_an_unknown_route_is_a_result_that_lists_what_the_graph_has(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path, {"app.py": PY_SERVER}), kind="siblings", route="GET /missing")
    assert "no route node named 'GET /missing'; the graph has 6 route node(s)" in out.text
    assert "GET /health" in out.text and "POST /run" in out.text
    assert "fallback: graph_query find" in out.text


def test_siblings_with_no_route_in_the_graph_says_so_and_falls_back_to_functions(
        tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER}, dispatch=False)  # no route in the graph
    text = q(tool, kind="siblings", route="save_note").text
    assert "the graph has no route node" in text and "dispatch requests inside a handler" in text
    assert "functions that call the same sensitive callees as" in text
    assert text.endswith("(no rows)")  # nothing else in this app calls execute
    unknown = q(tool, kind="siblings", route="nothing_here").text
    assert "no route node named 'nothing_here'" in unknown and "fallback:" in unknown


def test_the_function_fallback_lists_functions_that_share_data_access_and_their_guards(
        tmp_path: Path) -> None:
    src = '''import sqlite3


def read_note(db, owner, nid):
    if owner != current_user():
        raise PermissionError()
    return db.execute("select * from notes where id=?", (nid,))


def read_file(db, nid):
    return db.execute("select * from files where id=?", (nid,))


def unrelated(x):
    return x + 1


def current_user():
    return "u"
'''
    text = q(_tool(tmp_path, {"n.py": src}, dispatch=False), kind="siblings",
             route="read_file").text
    assert "read_note" in text and "unrelated" not in text
    assert "guards on it:" in text


def test_siblings_of_a_known_route_is_the_round_3_answer(tmp_path: Path) -> None:
    files = fixture_files("siblings")
    old = q(_tool(tmp_path / "o", files, v21=False, dispatch=False), kind="siblings",
            route="PUT /notes/<int:item_id>").text
    new = q(_tool(tmp_path / "n", files, v21=True, dispatch=False), kind="siblings",
            route="PUT /notes/<int:item_id>").text
    assert old == new


# --- unguarded_routes names the authn-only routes ----------------------------------------------


def test_unguarded_routes_names_the_routes_that_have_only_an_authn_guard(tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER})
    out = q(tool, kind="unguarded_routes", sink="run_job").text
    assert "(no rows)" in out  # POST /run: authenticate() counts as a guard
    assert "1 more route(s) reach it with an authn guard only" in out and "POST /run" in out
    assert 'guard_kinds=["authz", "ownership"]' in out
    listed = q(tool, kind="unguarded_routes", sink="run_job", guard_kinds=["authz"]).text
    assert "POST /run" in listed and "authn guard only" not in listed  # asked for: no note


def test_unguarded_routes_on_a_node_dispatcher(tmp_path: Path) -> None:
    out = q(_tool(tmp_path, {"server.js": JS_SERVER}), kind="unguarded_routes",
            sink="runReport").text
    assert "POST /report" in out and "ANY /one" in out and "GET /status" not in out


# --- the other routes of the same handler ---------------------------------------------


def test_siblings_lists_the_other_routes_of_the_same_dispatcher_and_what_each_reaches(
        tmp_path: Path) -> None:
    out = q(_tool(tmp_path, {"app.py": PY_SERVER}), kind="siblings", route="POST /run")
    text = out.text
    assert "other routes served by the same handler (do_POST), and what each reaches" in text
    notes = next(ln for ln in text.splitlines() if "POST /notes" in ln and "reaches:" in ln)
    assert "sql:db.execute" in notes and "guards: authn:authenticate, authz:require_admin" in notes
    assert "GET /health" not in text  # another handler (do_GET)
    shown = {(d["path"], d["line"]) for d in out.data}
    assert ("app.py", _line_of(PY_SERVER, 'self.path == "/notes"')) in shown  # a triage target


def test_the_round_3_tool_does_not_list_them(tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER}, v21=False)
    assert "other routes served by" not in q(tool, kind="siblings", route="POST /run").text


def test_a_route_with_no_neighbour_adds_nothing(tmp_path: Path) -> None:
    src = ("class H:\n    def do_GET(self):\n        if self.path == '/only':\n"
           "            go()\n\n\ndef go():\n    return 1\n")
    text = q(_tool(tmp_path, {"h.py": src}), kind="siblings", route="GET /only").text
    assert "other routes served by" not in text and text.endswith("(no rows)")


def test_routes_of_a_class_in_one_file_are_listed_when_there_is_no_dispatcher(
        tmp_path: Path) -> None:
    from v2fakes import fixture_files

    ctx = graph_ctx(tmp_path, fixture_files("csharp"))
    cg = CodeGraph(ctx)
    cg.build()
    g = cg.graph
    from ares.blue.tools.code_graph import queries

    by_cls: dict[tuple[str, str], list] = {}  # type: ignore[type-arg]
    for r in g.of_kind("route"):
        by_cls.setdefault((r.path, r.cls), []).append(r)
    route = next(rs[0] for (_p, cls), rs in by_cls.items() if cls and len(rs) > 1)
    label, rows = queries.colocated_routes(g, route)
    assert label.startswith("the same class (") and rows
    assert all(r.route.cls == route.cls and r.route.path == route.path for r in rows)
    assert route.id not in {r.route.id for r in rows}


def test_a_dispatcher_function_as_the_sink_reaches_its_routes(tmp_path: Path) -> None:
    out = q(_tool(tmp_path, {"app.py": PY_SERVER}), kind="unguarded_routes", sink="do_POST",
            guard_kinds=["ownership"]).text
    assert "POST /run" in out and "POST /notes" in out and "GET /health" not in out
    old = q(_tool(tmp_path / "o", {"app.py": PY_SERVER}, v21=False, dispatch=False),
            kind="unguarded_routes", sink="do_POST").text
    assert "(no rows)" in old


def _line_of(src: str, text: str) -> int:
    return next(i for i, ln in enumerate(src.splitlines(), 1) if text in ln)


def test_access_checks_are_listed_on_request_only(tmp_path: Path) -> None:
    tool = _tool(tmp_path, {"app.py": PY_SERVER})
    only = q(tool, kind="sinks", sink_class="access-check").text
    assert "sink[access-check]  self.authenticate" in only
    assert "sink[access-check]  require_admin" in only
    assert "not listed here" not in only
