"""The C# extractor (task 3.5): controllers, minimal APIs, ``[Authorize]``, EF Core, services."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import CSHARP_EDGES, CSHARP_NODES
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
    g = build_graph(graph_ctx(tmp_path, fixture="csharp"), mode).graph
    assert node_set(g) == set(CSHARP_NODES) and edge_set(g) == set(CSHARP_EDGES)


@needs_ts
def test_tree_sitter_edges_are_syntactic_where_read_off_the_parse(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto")
    assert "csharp: tree-sitter (6/6 files)" in cg.header()
    conf = {(e.kind, e.src.split(":", 1)[1], e.dst.split(":", 1)[1]): e.confidence
            for e in cg.graph.edges}
    assert conf[("routes_to", "GET /api/docs/{id}", "DocsController.Get")] == "syntactic"
    assert conf[("calls", "DocService.Get", "DocRepository.Find")] == "syntactic"  # typed field
    assert conf[("maps_to", "UpdateDocDto", "Doc")] == "syntactic"  # _mapper.Map<Doc>(dto)
    assert conf[("touches", "DocRepository.Save", "Doc")] == "inferred"


def test_with_the_extra_missing_the_header_says_regex_and_edges_are_lexical(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    block_tree_sitter(monkeypatch)
    cg = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto")
    assert "csharp: regex (6/6 files)" in cg.header() and cg.graph.status == "ok"
    assert edge_set(cg.graph) == set(CSHARP_EDGES)
    assert {e.confidence for e in cg.graph.edges} == {"lexical"}


def test_controller_conventions_route_template_guards_and_anonymous(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto").graph
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert set(routes) == {"GET /api/docs/{id}", "PUT /api/docs/{id}", "GET /api/docs/public/{id}",
                           "GET /health", "PUT /v2/docs/{id}", "DELETE /admin/docs/{id}"}
    assert routes["PUT /api/docs/{id}"].framework == "aspnet"  # [controller] -> docs
    ctrl = g.nodes["Controllers/DocsController.cs:DocsController"]
    assert ctrl.bases == "ControllerBase"
    assert ("guarded_by", "DocsController", "guard:Authorize") in edge_set(g)
    assert g.nodes["Controllers/DocsController.cs:guard:Authorize"].guard_kind == "authn"
    public = g.nodes["Controllers/DocsController.cs:DocsController.GetPublic"]
    assert public.note == "anonymous" and public.kind == "handler"  # an explicit opt-out


def test_minimal_api_group_guard_prefix_and_per_route_policy(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto").graph
    (gg,) = g.global_guards
    assert (gg.path, gg.receiver, gg.prefix) == ("Program.cs", "api", "/v2")
    assert g.nodes[gg.guard].guard_kind == "authn"
    admin = [e for e in g.edges
             if e.kind == "guarded_by" and e.src.endswith("DELETE /admin/docs/{id}")]
    assert [g.nodes[e.dst].guard_kind for e in admin] == ["authz"]  # ("Admin") names a policy
    assert g.nodes["Program.cs:GET /health"].kind == "route"
    assert ("routes_to", "GET /health", "anon@4") in edge_set(g)  # the inline lambda


def test_ef_core_dbset_property_aliases_the_entity_and_repositories_touch_it(
        tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto").graph
    assert g.nodes["Data/DocRepository.cs:AppDbContext"].kind == "repository"  # DbContext base
    assert g.nodes["Models/Doc.cs:Doc"].kind == "entity"  # [Table("docs")]
    touches = {(e.src.split(":", 1)[1], e.op) for e in g.edges if e.kind == "touches"}
    assert touches == {("DocRepository.Find", "read"), ("DocRepository.Save", "write")}
    assert g.nodes["Models/Doc.cs:UpdateDocDto"].kind == "dto"  # a record
    assert g.nodes["Models/Doc.cs:UpdateDocDto"].evidence == "csharp record"


def test_services_resolve_through_constructor_injected_interfaces(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="csharp"), "auto").graph
    # the controller holds an IDocService; the class implementing it owns Get/Update
    assert ("calls", "DocsController.Get", "DocService.Get") in edge_set(g)
    assert ("calls", "DocService.Update", "DocRepository.Save") in edge_set(g)
    assert g.nodes["Services/DocService.cs:DocService"].kind == "service"


def test_a_security_fallback_policy_is_unresolved_config_security(tmp_path: Path) -> None:
    src = ("var b = WebApplication.CreateBuilder(args);\n"
           "b.Services.AddAuthorization(o => { o.FallbackPolicy = new Policy(); });\n"
           "var app = b.Build();\napp.MapGet('/x', () => 1);\n")
    g = build_graph(graph_ctx(tmp_path, {"Program.cs": src.replace("'", '"')}), "auto").graph
    assert g.unresolved_security
