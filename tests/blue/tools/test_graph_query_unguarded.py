"""``graph_query`` ``unguarded_routes`` (task 3.10): routes with a call path to a sink and no
guard of the listed kinds on it. Structure, never a finding."""

from __future__ import annotations

from pathlib import Path

from v2fakes import graph_ctx, q, query_tool

from ares.blue.tools.code_graph import queries
from ares.blue.tools.code_graph.build import CodeGraph


def _rows(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if "  route  " in ln]


def test_a_guarded_and_an_unguarded_route_to_the_same_sink(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="app"))[0]
    out = q(tool, kind="unguarded_routes", sink="save_doc").text
    assert [r.split("  ")[2] for r in _rows(out)] == ["DELETE /docs/{doc_id}"]
    assert "path: DELETE /docs/{doc_id} -> delete_doc -> save_doc" in out
    assert "guards seen: none found; none of kind authn/authz/ownership found on this path" in out
    # with only `ownership` listed, the route that has just authn joins the delete route
    own = q(tool, kind="unguarded_routes", sink="save_doc", guard_kinds=["ownership"]).text
    assert {r.split("  ")[2] for r in _rows(own)} == {"DELETE /docs/{doc_id}"}  # PUT has it
    authz = q(tool, kind="unguarded_routes", sink="save_doc", guard_kinds=["authz"]).text
    assert {r.split("  ")[2] for r in _rows(authz)} == {"DELETE /docs/{doc_id}",
                                                         "PUT /docs/{doc_id}"}
    assert "authn:get_current_user (handler)" in authz  # what WAS seen is shown


def test_a_sink_may_be_a_callee_identifier(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="app"))[0]
    out = q(tool, kind="unguarded_routes", sink="execute").text
    assert [r.split("  ")[2] for r in _rows(out)] == ["DELETE /docs/{doc_id}"]
    assert "(no rows)" in q(tool, kind="unguarded_routes", sink="os.system").text
    qualified = q(tool, kind="unguarded_routes", sink="session.execute").text
    assert len(_rows(qualified)) == 1


def test_a_guard_on_the_class_on_a_base_class_and_a_global_one_all_count(
        tmp_path: Path) -> None:
    cs = ("[Authorize]\npublic class BaseController : ControllerBase { }\n\n"
          "[ApiController]\n[Route(\"api/[controller]\")]\npublic class AController : "
          "BaseController\n{\n    [HttpGet(\"{id}\")]\n    public int Get(int id)\n    {\n"
          "        return Db.Sink(id);\n    }\n}\n\n"
          "[ApiController]\n[Route(\"api/[controller]\")]\npublic class BController : "
          "ControllerBase\n{\n    [HttpGet(\"{id}\")]\n    public int Get(int id)\n    {\n"
          "        return Db.Sink(id);\n    }\n}\n\n"
          "public static class Db\n{\n    public static int Sink(int id)\n    {\n"
          "        return id;\n    }\n}\n")
    tool = query_tool(graph_ctx(tmp_path, {"Controllers.cs": cs}))[0]
    out = q(tool, kind="unguarded_routes", sink="Db.Sink").text
    assert [r.split("  ")[2] for r in _rows(out)] == ["GET /api/b/{id}"]  # A has a base guard
    # global middleware registered ahead of the route counts; behind it, it does not
    js = ("const router = require('express').Router();\n"
          "router.get('/early', (req, res) => { db.run(req.query.q); });\n"
          "router.use(requireAuth);\n"
          "router.get('/late', (req, res) => { db.run(req.query.q); });\n"
          "function requireAuth(req, res, next) { next(); }\n")
    tool2 = query_tool(graph_ctx(tmp_path / "js", {"routes.js": js}))[0]
    out2 = q(tool2, kind="unguarded_routes", sink="run").text
    assert [r.split("  ")[2] for r in _rows(out2)] == ["GET /early"]


def test_a_guard_of_a_kind_that_is_not_listed_does_not_count(tmp_path: Path) -> None:
    src = ("@app.get('/a')\n@login_required\ndef a():\n    return danger()\n\n\n"
           "def danger():\n    return 1\n")
    tool = query_tool(graph_ctx(tmp_path, {"a.py": src}))[0]
    assert "(no rows)" in q(tool, kind="unguarded_routes", sink="danger").text
    only_authz = q(tool, kind="unguarded_routes", sink="danger", guard_kinds=["authz"]).text
    assert len(_rows(only_authz)) == 1 and "authn:login_required (handler)" in only_authz


def test_unresolved_config_level_security_is_marked_on_the_row(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="java"))[0]
    out = q(tool, kind="unguarded_routes", sink="DocService.remove").text
    assert [r.split("  ")[2] for r in _rows(out)] == ["DELETE /api/docs/{id}"]
    assert "guards unresolved: config-level security present" in out


def test_allow_anonymous_opts_out_of_the_class_level_guard(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="csharp"))[0]
    out = q(tool, kind="unguarded_routes", sink="DocRepository.Find").text
    assert [r.split("  ")[2] for r in _rows(out)] == ["GET /api/docs/public/{id}"]
    assert "an explicit opt-out (anonymous) is present" in out


def test_the_wording_is_structural_never_a_finding(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, fixture="app"))[0]
    out = q(tool, kind="unguarded_routes", sink="save_doc").text
    assert out.splitlines()[1].endswith("(structure only, not a finding)")
    assert "none found" in out
    for word in ("vulnerab", "exploit", "bypass", "missing"):
        assert word not in out.lower()


def test_the_query_function_walks_only_calls_and_routes_to_within_eight_steps() -> None:
    assert queries.MAX_DEPTH == 8 and queries.CHAIN_EDGES == ("routes_to", "calls")
    assert CodeGraph  # the module under test is imported for its builder
