"""The Python extractor (task 3.3): stdlib ``ast``, always available, ``syntactic``."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import APP_EDGES, APP_NODES, SIBLINGS_EDGES, SIBLINGS_NODES
from v2fakes import build_graph, edge_set, fixture_files, graph_ctx, node_set

from ares.blue.tools.code_graph import extract_python
from ares.blue.tools.code_graph.model import EDGE_KINDS, NODE_KINDS

DJANGO = {
    "urls.py": ("from django.urls import path\nfrom . import views\n\n"
                "urlpatterns = [\n    path('notes/<int:pk>/', views.note_detail),\n"
                "    path('boards/', views.BoardView.as_view()),\n]\n"),
    "views.py": ("from django.contrib.auth.decorators import login_required\n"
                 "from rest_framework.views import APIView\n\n\n"
                 "@login_required\ndef note_detail(request, pk):\n    return None\n\n\n"
                 "class BoardView(APIView):\n    def get(self, request):\n        return None\n"),
}
SERVICE_AND_CONFIG = {
    "svc.py": ("from .repo import load_doc\n\n\nclass DocService:\n"
               "    def __init__(self, repo: DocRepo):\n        self.repo = repo\n\n"
               "    def fetch(self, doc_id):\n        return load_doc(doc_id)\n"),
    ".env.example": "SECRET_KEY=hunter2\nDATABASE_URL=postgres://u:p@h/db\n",
}


def _graph(tmp_path: Path, files: dict[str, str]):  # type: ignore[no-untyped-def]
    return build_graph(graph_ctx(tmp_path, files)).graph


def test_fastapi_routes_depends_guards_models_and_sinks(tmp_path: Path) -> None:
    g = _graph(tmp_path, fixture_files("app"))
    assert node_set(g) == set(APP_NODES) and edge_set(g) == set(APP_EDGES)
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert set(routes) == {"GET /docs/{doc_id}", "PUT /docs/{doc_id}", "DELETE /docs/{doc_id}"}
    assert routes["PUT /docs/{doc_id}"].framework == "fastapi"
    # syntactic where read off the parse, inferred where it is a name or convention
    by = {(e.kind, short_(e.src), short_(e.dst)): e for e in g.edges}
    assert by[("routes_to", "PUT /docs/{doc_id}", "update_doc")].confidence == "syntactic"
    assert by[("calls", "read_doc", "load_doc")].confidence == "inferred"  # cross-file, by name
    assert by[("maps_to", "DocUpdate", "Doc")].confidence == "inferred"  # same stem
    assert by[("touches", "save_doc@execute:10", "Doc")].op == "write"  # UPDATE docs
    assert by[("touches", "load_doc@db", "Doc")].op == "read"


def short_(i: str) -> str:
    return i.split(":", 1)[1]


def test_flask_blueprint_routes_with_methods_and_decorator_guards(tmp_path: Path) -> None:
    g = _graph(tmp_path, fixture_files("siblings"))
    assert node_set(g) == set(SIBLINGS_NODES) and edge_set(g) == set(SIBLINGS_EDGES)
    route = next(n for n in g.nodes.values() if n.name == "PUT /notes/<int:item_id>")
    assert route.method == "PUT" and route.framework == "flask"
    guards = {n.name for n in g.nodes.values() if n.kind == "guard"}
    assert "login_required" in guards


def test_django_urls_and_class_views(tmp_path: Path) -> None:
    g = _graph(tmp_path, DJANGO)
    routes = {n.name: n for n in g.nodes.values() if n.kind == "route"}
    assert set(routes) == {"ANY /notes/<int:pk>/", "ANY /boards/"}
    assert routes["ANY /boards/"].framework == "django"
    assert ("routes_to", "ANY /notes/<int:pk>/", "note_detail") in edge_set(g)
    assert ("routes_to", "ANY /boards/", "BoardView") in edge_set(g)
    assert ("guarded_by", "note_detail", "guard:login_required") in edge_set(g)
    assert g.nodes["views.py:BoardView"].kind == "handler"  # bound to a route


def test_every_node_kind_and_every_edge_kind_is_produced(tmp_path: Path) -> None:
    files = {**fixture_files("app"), **SERVICE_AND_CONFIG}
    g = _graph(tmp_path, files)
    assert {n.kind for n in g.nodes.values()} == set(NODE_KINDS)
    assert {e.kind for e in g.edges} == set(EDGE_KINDS)
    assert g.nodes["svc.py:DocService"].kind == "service"
    assert g.nodes["svc.py:DocService"].confidence == "inferred"  # a naming convention
    assert g.nodes["svc.py:DocService.fetch"].kind == "service"


@pytest.mark.parametrize("line", [
    "if doc.owner_id != current_user.id:\n        abort(403)",
    "if item.user_id != request.user.id:\n        raise PermissionError",
    "if note.account_id == request.user.account_id:\n        pass",
    "items = Item.query.filter(Item.owner_id == current_user.id).all()",
])
def test_an_ownership_guard_is_created_for_a_principal_versus_owner_comparison(
        tmp_path: Path, line: str) -> None:
    src = ("from x import current_user, request, principal\n\n\n"
           f"def update(doc, item, note):\n    {line}\n    return doc\n")
    g = _graph(tmp_path, {"views.py": src})
    owners = [n for n in g.nodes.values() if n.kind == "guard" and n.guard_kind == "ownership"]
    assert len(owners) == 1 and owners[0].confidence == "inferred"
    assert any(e.kind == "guarded_by" and e.confidence == "inferred" for e in g.edges)


@pytest.mark.parametrize("line", [
    "if doc.owner_id != other.id:\n        abort(403)",       # no principal
    "if current_user.is_active:\n        pass",                # a principal, no owner field
    "x = doc.owner_id",                                         # an owner field, no comparison
    "if doc.title == current_user.name:\n        pass",         # no owner field
    "# if doc.owner_id != current_user.id: (a comment)",
])
def test_no_ownership_guard_without_both_sides_of_the_comparison(
        tmp_path: Path, line: str) -> None:
    src = f"def update(doc, other):\n    {line}\n    return doc\n"
    g = _graph(tmp_path, {"views.py": src})
    assert not [n for n in g.nodes.values() if n.guard_kind == "ownership"]


def test_a_decorator_that_is_not_a_guard_adds_no_guard(tmp_path: Path) -> None:
    src = ("@app.route('/a')\n@cache.cached(timeout=5)\n@limiter.limit('5/m')\n"
           "def a():\n    return 1\n")
    g = _graph(tmp_path, {"a.py": src})
    assert not [n for n in g.nodes.values() if n.kind == "guard"]


def test_fastapi_depends_is_a_guard_only_when_it_looks_like_one(tmp_path: Path) -> None:
    src = ("from fastapi import APIRouter, Depends\nrouter = APIRouter()\n\n\n"
           "@router.get('/x')\ndef x(db=Depends(get_db), user=Depends(get_current_user),"
           " admin=Depends(require_admin_role)):\n    return 1\n")
    g = _graph(tmp_path, {"r.py": src})
    guards = {(n.name, n.guard_kind) for n in g.nodes.values() if n.kind == "guard"}
    assert guards == {("get_current_user", "authn"), ("require_admin_role", "authz")}


def test_global_guard_from_before_request_and_fastapi_dependencies(tmp_path: Path) -> None:
    src = ("from flask import Flask, abort\napp = Flask(__name__)\n\n\n"
           "@app.before_request\ndef check_auth():\n    abort(401)\n\n\n"
           "@app.route('/p')\ndef p():\n    return 1\n")
    g = _graph(tmp_path, {"app.py": src})
    assert [gg.receiver for gg in g.global_guards] == ["app"]
    src2 = ("from fastapi import FastAPI, Depends\napp = FastAPI(dependencies=["
            "Depends(verify_token)])\n")
    g2 = _graph(tmp_path / "b", {"m.py": src2})
    assert len(g2.global_guards) == 1 and g2.global_guards[0].receiver == "app"


def test_a_rejected_file_is_reported_and_the_lexical_facts_match_the_ast_facts(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    files = fixture_files("app")
    ast_graph = _graph(tmp_path / "a", files)

    def reject(_text: str, _path: str):  # type: ignore[no-untyped-def]
        raise SyntaxError("forced")

    monkeypatch.setattr(extract_python, "collect", reject)
    cg = build_graph(graph_ctx(tmp_path / "b", files))
    assert cg.graph.langs["python"].extractor == "regex" and cg.graph.langs["python"].parsed == 0
    assert edge_set(cg.graph) == edge_set(ast_graph) and node_set(cg.graph) == node_set(
        ast_graph)
    assert all(e.confidence == "lexical" for e in cg.graph.edges)
    assert all(n.confidence == "lexical" for n in cg.graph.nodes.values())


def test_the_collector_reads_facts_without_executing_anything() -> None:
    facts = extract_python.collect(
        "import os\nos.system('echo no')\n\nclass A(Base):\n    __tablename__ = 'a'\n\n"
        "@app.get('/x')\ndef f(a: int, b=Depends(g)):\n    return h(a)\n", "m.py")
    assert [c.name for c in facts.classes] == ["A"] and facts.classes[0].aliases == ["a"]
    assert [p.name for p in facts.funcs[0].params] == ["a", "b"]
    assert facts.funcs[0].attrs[0].name == "app.get" and "os" in facts.imports
    assert {c.name for c in facts.calls} == {"system", "h"}
