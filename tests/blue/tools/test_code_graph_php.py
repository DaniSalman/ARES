"""The PHP extractor (task 3.7): Laravel routes with middleware, controllers, Eloquent models,
FormRequests. Decision (design open question 4): the tree-sitter-php grammar is cheap to pin
(a binary wheel), so PHP shares the generic tree-sitter walker; without the extra, the lexical
extractor reads it."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import PHP_EDGES, PHP_NODES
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
    g = build_graph(graph_ctx(tmp_path, fixture="php"), mode).graph
    assert node_set(g) == set(PHP_NODES) and edge_set(g) == set(PHP_EDGES)


@needs_ts
def test_tree_sitter_edges_are_syntactic_where_read_off_the_parse(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="php"), "auto")
    assert "php: tree-sitter (4/4 files)" in cg.header()
    conf = {(e.kind, e.src.split(":", 1)[1], e.dst.split(":", 1)[1]): e.confidence
            for e in cg.graph.edges}
    assert conf[("guarded_by", "GET /docs/{doc}", "guard:auth")] == "syntactic"
    assert conf[("uses_dto", "DocController.update", "UpdateDocRequest")] == "syntactic"


def test_with_the_extra_missing_the_graph_is_lexical_and_complete(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    block_tree_sitter(monkeypatch)
    cg = build_graph(graph_ctx(tmp_path, fixture="php"), "auto")
    assert "php: regex (4/4 files)" in cg.header()
    assert edge_set(cg.graph) == set(PHP_EDGES) and {e.confidence for e in cg.graph.edges} == {
        "lexical"}


def test_laravel_routes_middleware_and_policy_authorisation(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="php"), "auto").graph
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert set(routes) == {"GET /docs/{doc}", "PUT /docs/{doc}", "GET /open/{doc}"}
    assert routes["GET /open/{doc}"].framework == "laravel"
    assert not g.out_edges(routes["GET /open/{doc}"].id, ("guarded_by",))  # no middleware
    assert g.nodes["routes/web.php:guard:auth"].guard_kind == "authn"
    update = g.nodes["app/Http/Controllers/DocController.php:DocController.update"]
    guards = [g.nodes[e.dst] for e in g.out_edges(update.id, ("guarded_by",))]
    assert [x.guard_kind for x in guards] == ["authz"]  # $this->authorize('update', $doc)


def test_eloquent_models_and_form_requests(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="php"), "auto").graph
    assert g.nodes["app/Models/Doc.php:Doc"].kind == "entity"
    assert g.nodes["app/Http/Requests/UpdateDocRequest.php:UpdateDocRequest"].kind == "dto"
    assert ("touches", "DocController.update@db", "Doc") in edge_set(g)


def test_route_groups_and_resources_are_reported_not_guessed(tmp_path: Path) -> None:
    src = ("<?php\nRoute::middleware('auth')->group(function () {\n"
           "    Route::get('/a', [AController::class, 'index']);\n});\n"
           "Route::resource('photos', PhotoController::class)->middleware('can:manage');\n")
    g = build_graph(graph_ctx(tmp_path, {"routes/api.php": src}), "auto").graph
    assert g.unresolved_security  # a group's middleware is not resolved onto its routes
    assert ("guarded_by", "ANY /photos", "guard:can:manage") in edge_set(g)
