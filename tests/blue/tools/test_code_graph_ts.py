"""The TypeScript/JavaScript extractor (task 3.4): Express and Fastify chains, NestJS guards,
TypeORM/Sequelize/Mongoose models, query sites. tree-sitter when the extra is installed, the
lexical fallback otherwise: the structure is the same, the confidence is not."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import TS_EDGES, TS_NODES
from v2fakes import (
    TS_INSTALLED,
    block_tree_sitter,
    build_graph,
    edge_set,
    graph_ctx,
    node_set,
)

needs_ts = pytest.mark.skipif(not TS_INSTALLED, reason="the graph extra is not installed")


@pytest.mark.parametrize("mode", ["regex", "auto"])
def test_the_fixtures_expected_edge_set(tmp_path: Path, mode: str) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="ts"), mode).graph
    assert node_set(g) == set(TS_NODES) and edge_set(g) == set(TS_EDGES)


@needs_ts
def test_tree_sitter_reads_syntactic_edges_and_names_itself(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="ts"), "auto")
    assert "typescript: tree-sitter (6/6 files)" in cg.header()
    assert "javascript: tree-sitter (2/2 files)" in cg.header()
    conf = {(e.kind, e.src.split(":", 1)[1], e.dst.split(":", 1)[1]): e.confidence
            for e in cg.graph.edges}
    assert conf[("routes_to", "GET /docs/:id", "DocsController.findOne")] == "syntactic"
    assert conf[("calls", "DocsController.findOne", "DocsService.findOne")] == "syntactic"
    assert conf[("maps_to", "UpdateDocDto", "Doc")] == "inferred"  # same stem: a name
    assert conf[("touches", "DocsService.update@db", "Doc")] == "inferred"


def test_with_the_extra_missing_the_lexical_extractor_reads_it_and_the_arm_still_runs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    block_tree_sitter(monkeypatch)
    cg = build_graph(graph_ctx(tmp_path, fixture="ts"), "auto")
    assert cg.graph.status == "ok"
    assert "typescript: regex (6/6 files)" in cg.header()
    assert edge_set(cg.graph) == set(TS_EDGES)
    assert all(e.confidence == "lexical" for e in cg.graph.edges)


def test_nest_controller_prefix_methods_and_class_and_method_guards(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="ts"), "auto").graph
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert routes["PUT /docs/:id"].framework == "nest" and routes["GET /docs/:id"].method == "GET"
    kinds = {n.name: n.guard_kind for n in g.nodes.values() if n.kind == "guard"}
    assert kinds == {"AuthGuard": "authn", "RolesGuard": "authz", "requireAuth": "authn"}
    # the guards are the project's own classes and functions, so they ARE the guard nodes
    assert g.nodes["src/auth.guard.ts:AuthGuard"].kind == "guard"
    assert g.nodes["src/middleware.js:requireAuth"].kind == "guard"


def test_express_global_use_registers_after_earlier_routes_only(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="ts"), "auto").graph
    assert [(x.path, x.line, x.receiver) for x in g.global_guards] == [("src/routes.js", 9,
                                                                        "router")]
    ping = g.nodes["src/routes.js:GET /ping"]
    assert ping.line < g.global_guards[0].line  # registered before use(): not covered


def test_express_route_chain_fastify_prehandler_and_database_sinks(tmp_path: Path) -> None:
    src = ("const app = require('express')();\nconst fastify = require('fastify')();\n"
           "app.route('/a').get(listA).post(addA);\n"
           "fastify.get('/f', { preHandler: authenticate }, async (req) => {\n"
           "  return db.query('SELECT * FROM users WHERE id = ' + req.query.id);\n});\n"
           "axios.get('/not-a-route', cfg);\nmap.get('k');\n")
    g = build_graph(graph_ctx(tmp_path, {"app.js": src}), "auto").graph
    routes = {n.name for n in g.nodes.values() if n.kind == "route"}
    assert routes == {"GET /a", "POST /a", "GET /f"}  # axios.get and map.get are not routes
    assert ("guarded_by", "GET /f", "guard:authenticate") in edge_set(g)
    site = next(n for n in g.nodes.values() if n.kind == "repository")
    assert site.name.startswith("query@") and ("calls", "anon@4", site.id.split(":", 1)[1]) in (
        edge_set(g))


def test_model_definitions_mongoose_and_sequelize_are_entities(tmp_path: Path) -> None:
    src = ("const mongoose = require('mongoose');\nconst Note = mongoose.model('Note', schema);\n"
           "const Task = sequelize.define('Task', { title: DataTypes.STRING });\n"
           "class User extends Model {}\n")
    g = build_graph(graph_ctx(tmp_path, {"models.js": src}), "auto").graph
    assert {(n.kind, n.name) for n in g.nodes.values() if n.kind == "entity"} == {
        ("entity", "Note"), ("entity", "Task"), ("entity", "User")}


def test_a_syntax_error_in_one_file_degrades_that_file_only(tmp_path: Path) -> None:
    files = {"ok.ts": "export function good(a: string) { return a; }\n",
             "bad.ts": "export function broken( {\n  const = ;\n}}}\n"}
    cg = build_graph(graph_ctx(tmp_path, files), "auto")
    assert cg.graph.status == "ok" and "ok.ts:good" in cg.graph.nodes
    st = cg.graph.langs["typescript"]
    assert st.seen == 2 and st.parsed == 2  # the broken one still yields a (lexical) part
    if TS_INSTALLED:
        assert st.extractor == "tree-sitter+regex" and st.regex == 1
