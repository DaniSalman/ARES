"""The Java extractor (task 3.6): Spring MVC, JPA, ``@PreAuthorize``, ``SecurityFilterChain``."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import JAVA_EDGES, JAVA_NODES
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
    g = build_graph(graph_ctx(tmp_path, fixture="java"), mode).graph
    assert node_set(g) == set(JAVA_NODES) and edge_set(g) == set(JAVA_EDGES)


@needs_ts
def test_tree_sitter_edges_are_syntactic_where_read_off_the_parse(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="java"), "auto")
    assert "java: tree-sitter (4/4 files)" in cg.header()
    conf = {(e.kind, e.src.split(":", 1)[1], e.dst.split(":", 1)[1]): e.confidence
            for e in cg.graph.edges}
    assert conf[("routes_to", "GET /api/docs/{id}", "DocController.get")] == "syntactic"
    assert conf[("touches", "DocRepository", "Doc")] == "syntactic"  # JpaRepository<Doc, Long>
    assert conf[("guarded_by", "DocController.get", "guard:PreAuthorize")] == "syntactic"


def test_with_the_extra_missing_the_graph_is_lexical_and_complete(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    block_tree_sitter(monkeypatch)
    cg = build_graph(graph_ctx(tmp_path, fixture="java"), "auto")
    assert "java: regex (4/4 files)" in cg.header()
    assert edge_set(cg.graph) == set(JAVA_EDGES)
    assert {e.confidence for e in cg.graph.edges} == {"lexical"}


def test_spring_mvc_prefix_methods_guards_and_dtos(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="java"), "auto").graph
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert set(routes) == {"GET /api/docs/{id}", "PUT /api/docs/{id}", "DELETE /api/docs/{id}"}
    assert all(r.framework == "spring" for r in routes.values())
    guard_kinds = {(n.name, n.guard_kind) for n in g.nodes.values() if n.kind == "guard"}
    assert ("PreAuthorize", "authn") in guard_kinds  # isAuthenticated()
    assert ("PreAuthorize", "authz") in guard_kinds  # hasRole('USER')
    # DELETE has no guard on the handler: an absence the extractor reports as none found
    delete = next(e for e in g.edges if e.kind == "routes_to"
                  and e.src.endswith("DELETE /api/docs/{id}"))
    assert not g.out_edges(delete.dst, ("guarded_by",))
    assert g.nodes["src/main/java/app/Model.java:DocDto"].evidence == "java record"
    assert g.nodes["src/main/java/app/Model.java:Doc"].kind == "entity"  # @Entity


def test_security_filter_chain_is_a_config_node_with_unresolved_guards(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="java"), "auto").graph
    cfg = [n for n in g.nodes.values() if n.kind == "config" and n.note == "unresolved-security"]
    assert cfg and {n.name for n in cfg} == {"security"}
    assert set(g.unresolved_security) == {n.id for n in cfg}
    assert g.nodes["src/main/java/app/SecurityConfig.java:SecurityConfig"].kind == "config"


def test_jpa_repository_contract_touches_its_entity_and_service_calls_reach_it(
        tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="java"), "auto").graph
    assert g.nodes["src/main/java/app/Model.java:DocRepository"].kind == "repository"
    assert ("touches", "DocRepository", "Doc") in edge_set(g)
    # a Spring Data method the project does not define reaches the declared type itself
    assert ("calls", "DocService.remove", "DocRepository") in edge_set(g)
    assert g.nodes["src/main/java/app/DocService.java:DocService"].kind == "service"
