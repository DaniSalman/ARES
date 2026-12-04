"""The graph core (task 3.2): the node and edge model, determinism, caps, refresh, config
keys, degradation and the no-leak boundary."""

from __future__ import annotations

import ast
import dataclasses
import inspect
import json
from pathlib import Path

import pytest
from graph_expected import APP_EDGES, APP_NODES
from v2fakes import build_graph, edge_set, fixture_files, graph_ctx, node_set

import ares.blue.tools.code_graph as pkg
from ares.blue.tools.code_graph import build as build_mod
from ares.blue.tools.code_graph.build import CodeGraph, Limits, config_keys
from ares.blue.tools.code_graph.model import (
    CONFIDENCES,
    EDGE_KINDS,
    GUARD_KINDS,
    NODE_KINDS,
    Edge,
    Node,
)

# --- the model ------------------------------------------------------------------------


def test_the_kinds_are_closed() -> None:
    assert NODE_KINDS == ("route", "handler", "service", "repository", "dto", "entity", "guard",
                          "config", "symbol")
    assert EDGE_KINDS == ("routes_to", "calls", "uses_dto", "maps_to", "touches", "guarded_by")
    assert CONFIDENCES == ("syntactic", "inferred", "lexical")
    assert GUARD_KINDS == ("authn", "authz", "ownership")
    with pytest.raises(ValueError, match="node kind"):
        Node(id="a:b", kind="vulnerability", name="b", path="a", line=1)
    with pytest.raises(ValueError, match="edge kind"):
        Edge("causes", "a", "b", "a:1")
    with pytest.raises(ValueError, match="confidence"):
        Edge("calls", "a", "b", "a:1", "certain")
    with pytest.raises(ValueError, match="guard kind"):
        Node(id="a:g", kind="guard", name="g", path="a", line=1)


def test_every_node_and_edge_carries_evidence_and_a_known_confidence(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, fixture="app")).graph
    assert node_set(g) == set(APP_NODES) and edge_set(g) == set(APP_EDGES)
    assert all(e.confidence in CONFIDENCES and e.evidence.count(":") >= 1 for e in g.edges)
    assert all(n.line >= 1 and n.path and n.id.startswith(n.path + ":") for n in g.nodes.values())
    assert {n.kind for n in g.nodes.values()} == {"route", "handler", "repository", "dto",
                                                   "entity", "guard", "symbol"}


# --- determinism ----------------------------------------------------------------------


def test_equal_trees_give_equal_digests_and_a_change_changes_it(tmp_path: Path) -> None:
    a = build_graph(graph_ctx(tmp_path / "a", fixture="app"))
    b = build_graph(graph_ctx(tmp_path / "b", fixture="app"))
    assert a.graph.digest() == b.graph.digest() and len(a.graph.digest()) == 64
    files = fixture_files("app")
    files["auth.py"] += "\n\ndef another(x):\n    return x\n"
    c = build_graph(graph_ctx(tmp_path / "c", files))
    assert c.graph.digest() != a.graph.digest()


def test_files_outside_the_workspace_do_not_change_the_graph(tmp_path: Path) -> None:
    ctx1 = graph_ctx(tmp_path / "one", fixture="app")
    ctx2 = graph_ctx(tmp_path / "two", fixture="app")
    (tmp_path / "one" / "oracle_poc.py").write_text("def exploit():\n    return 'PWN'\n")
    (tmp_path / "two" / "oracle_poc.py").write_text("def other():\n    return 'DIFFERENT'\n")
    (tmp_path / "two" / "reference_fix.patch").write_text("--- a\n+++ b\n")
    d1 = build_graph(ctx1).graph.digest()
    d2 = build_graph(ctx2).graph.digest()
    assert d1 == d2  # an oracle-like file OUTSIDE the workspace cannot reach the graph


def test_adding_a_file_changes_only_that_files_rows(tmp_path: Path) -> None:
    files = fixture_files("app")
    before = build_graph(graph_ctx(tmp_path / "a", files)).graph
    files["extra.py"] = "def helper(x):\n    return x\n"
    after = build_graph(graph_ctx(tmp_path / "b", files)).graph
    assert {n.id for n in after.nodes.values()} - {n.id for n in before.nodes.values()} == {
        "extra.py:helper"}
    assert before.edges == after.edges


# --- caps, partial and unavailable ----------------------------------------------------


def test_a_cap_gives_a_partial_graph_that_says_so(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="app"), limits=Limits(max_files=2))
    assert cg.graph.status == "partial" and cg.header().endswith("index: partial")
    assert 0 < len(cg.graph.nodes)
    cg2 = build_graph(graph_ctx(tmp_path / "n", fixture="app"), limits=Limits(max_nodes=3))
    assert cg2.graph.status == "partial"


def test_a_wall_clock_cap_gives_a_partial_graph(tmp_path: Path) -> None:
    ticks = iter(range(0, 1000, 10))
    cg = build_graph(graph_ctx(tmp_path, fixture="app"), limits=Limits(wall_s=15.0),
                     clock=lambda: float(next(ticks)))
    assert cg.graph.status == "partial"


def test_an_oversized_file_is_skipped_not_fatal(tmp_path: Path) -> None:
    files = {"big.py": "x = 1\n" * 10, "ok.py": "def f():\n    return 1\n"}
    cg = build_graph(graph_ctx(tmp_path, files), limits=Limits(max_file_bytes=40))
    assert "ok.py:f" in cg.graph.nodes and cg.graph.status == "ok"


def test_an_internal_error_leaves_the_graph_unavailable_with_a_reason(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_parts: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(build_mod, "link", boom)
    cg = build_graph(graph_ctx(tmp_path, fixture="app"))
    assert cg.graph.status == "unavailable:RuntimeError" and not cg.graph.nodes
    assert cg.refresh().status == "unavailable:RuntimeError"  # never silently recovers
    assert cg.summary()["status"] == "unavailable:RuntimeError"


def test_an_unknown_extractor_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="extractor"):
        CodeGraph(graph_ctx(tmp_path, {"a.py": "x = 1\n"}), extractor="magic")


# --- refresh --------------------------------------------------------------------------


def test_refresh_reflects_the_models_own_edits_and_re_extracts_only_what_changed(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = graph_ctx(tmp_path, fixture="app")
    cg = build_graph(ctx)
    calls: list[str] = []
    real = build_mod.extract_file
    monkeypatch.setattr(build_mod, "extract_file", lambda rel, *a, **k: (
        calls.append(rel), real(rel, *a, **k))[1])
    assert cg.refresh() is cg.graph and calls == []  # nothing changed: nothing re-read
    path = ctx.workspace / "main.py"
    path.write_text(path.read_text().replace("def read_doc(", "def read_document("))
    graph = cg.refresh()
    assert calls == ["main.py"]
    assert "main.py:read_document" in graph.nodes and "main.py:read_doc" not in graph.nodes
    (ctx.workspace / "brand_new.py").write_text("def fresh():\n    return 1\n")
    (ctx.workspace / "repo.py").unlink()
    graph = cg.refresh()
    assert "brand_new.py:fresh" in graph.nodes and "repo.py:load_doc" not in graph.nodes


# --- config keys: names and places, never values --------------------------------------


SECRETS = ("hunter2-password", "s3cr3t-jwt-value", "sk-live-abc123", "prod-db-host-xyz")


def test_config_key_names_are_stored_and_values_never(tmp_path: Path) -> None:
    files = {
        "appsettings.json": json.dumps({"ConnectionStrings": {"Default": SECRETS[0]},
                                        "Jwt": {"Secret": SECRETS[1]}}, indent=2),
        ".env.example": f"API_KEY={SECRETS[2]}\nexport DB_HOST={SECRETS[3]}\n# NOTE=comment\n",
        "src/main/resources/application.yml": f"spring:\n  datasource:\n    url: {SECRETS[3]}\n",
        "application.properties": f"server.port=8080\nsecret.key={SECRETS[1]}\n",
        "app.py": "x = 1\n",
    }
    g = build_graph(graph_ctx(tmp_path, files)).graph
    keys = {n.name for n in g.nodes.values() if n.kind == "config"}
    assert {"ConnectionStrings.Default", "Jwt.Secret", "API_KEY", "DB_HOST", "spring",
            "server.port", "secret.key"} <= keys
    blob = json.dumps([dataclasses.asdict(n) for n in g.nodes.values()]) + repr(g.edges)
    for secret in SECRETS:
        assert secret not in blob
    assert config_keys(".env", "A=1\n#B=2\n") == [("A", 1)]


# --- degradation ----------------------------------------------------------------------


def test_a_file_that_does_not_parse_degrades_to_the_lexical_extractor(tmp_path: Path) -> None:
    files = fixture_files("app")
    files["broken.py"] = "def oops(:\n    pass\n\n@app.get('/b')\ndef b():\n    return 1\n"
    cg = build_graph(graph_ctx(tmp_path, files))
    g = cg.graph
    assert g.status == "ok" and g.langs["python"].parsed == 4 and g.langs["python"].seen == 5
    assert g.langs["python"].extractor == "ast+regex" and "(4/5 files)" in cg.header()
    assert "broken.py:b" in g.nodes and "main.py:read_doc" in g.nodes  # the rest is indexed
    assert all(e.confidence == "lexical" for e in g.edges if e.evidence.startswith("broken.py"))


def test_an_extractor_crash_on_one_file_never_aborts_the_run(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.blue.tools.code_graph import extract_python

    real = extract_python.collect

    def flaky(text: str, path: str):  # type: ignore[no-untyped-def]
        if path == "repo.py":
            raise RecursionError("depth")
        return real(text, path)

    monkeypatch.setattr(extract_python, "collect", flaky)
    g = build_graph(graph_ctx(tmp_path, fixture="app")).graph
    assert g.status == "ok" and "repo.py:load_doc" in g.nodes and "main.py:read_doc" in g.nodes


def test_nothing_is_executed_or_imported(tmp_path: Path) -> None:
    marker = tmp_path / "executed.txt"
    files = {"evil.py": f"open({str(marker)!r}, 'w').write('x')\nimport os\n"
                        "def f():\n    return 1\n",
             "evil.js": f"require('fs').writeFileSync({str(marker)!r}, 'x');\n"}
    build_graph(graph_ctx(tmp_path / "ws", files))
    assert not marker.exists()


# --- what is indexed ------------------------------------------------------------------


def test_the_search_skip_rules_apply_and_symlinks_are_not_followed(tmp_path: Path) -> None:
    files = {"src/a.py": "def kept():\n    return 1\n",
             "node_modules/dep/x.py": "def skipped_dep():\n    return 1\n",
             ".git/hooks/h.py": "def skipped_git():\n    return 1\n"}
    ctx = graph_ctx(tmp_path / "ws", files)
    outside = tmp_path / "outside.py"
    outside.write_text("def outside_fn():\n    return 1\n")
    (ctx.workspace / "link.py").symlink_to(outside)
    g = build_graph(ctx).graph
    names = {n.name for n in g.nodes.values()}
    assert "kept" in names and not names & {"skipped_dep", "skipped_git", "outside_fn"}


def test_languages_without_an_extractor_are_reported_not_guessed(tmp_path: Path) -> None:
    files = {"main.go": "package main\nfunc main() {}\n", "lib.rs": "fn main() {}\n",
             "app.py": "def f():\n    return 1\n"}
    cg = build_graph(graph_ctx(tmp_path, files))
    assert cg.graph.not_indexed == {"go": 1, "rust": 1}
    assert "not indexed: go (1), rust (1)" in cg.header()
    assert {n.name for n in cg.graph.nodes.values()} == {"f"}  # no node invented for them


def test_the_header_names_the_extractor_and_files_per_language(tmp_path: Path) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture="app"))
    assert cg.header() == "index: python: ast (4/4 files)"
    summary = cg.summary()
    assert summary["files_seen"] == 4 and summary["files_parsed"] == 4
    assert summary["extractors"] == {"python": "ast"} and len(str(summary["graph_digest"])) == 64


# --- the no-leak boundary -------------------------------------------------------------

BANNED = ("cases", "oracles", "retest", "routes")


def _package_sources() -> list[Path]:
    root = Path(pkg.__file__).parent
    return [*sorted(root.glob("*.py")), root.parent / "graph_query.py"]


def test_the_package_imports_no_case_oracle_retest_or_route_map_module() -> None:
    for path in _package_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base, *[f"{base}.{a.name}" for a in node.names]]
            for name in names:
                parts = name.split(".")
                assert not (parts[:3] == ["ares", "eval", "blue"] and len(parts) > 3
                            and parts[3] in BANNED), f"{path.name} imports {name}"
                assert parts[-1] not in BANNED or parts[0] != "ares" or len(parts) < 4, name


def test_the_builder_takes_only_the_workspace_handle_and_output_options() -> None:
    params = set(inspect.signature(CodeGraph.__init__).parameters) - {"self"}
    # `dispatch` (v2.1) is a switch for what is READ off the code, not a way to hand it data
    assert params == {"ctx", "extractor", "limits", "clock", "dispatch"}
    for forbidden in ("case", "manifest", "oracle", "route_map", "reference", "pristine"):
        assert not any(forbidden in p for p in params)


def test_the_package_reads_nothing_but_the_workspace_from_the_context() -> None:
    for path in _package_sources():
        src = path.read_text(encoding="utf-8")
        if path.name == "graph_query.py":
            continue  # the tool reads the protected paths to mark rows, nothing else
        assert ".pristine" not in src and "ctx.task" not in src and ".counters" not in src, path
        for word in ("RunRecord", "ground_truth", "reference_fix", "canary", "route_map"):
            assert word not in src, f"{path.name} mentions {word}"
