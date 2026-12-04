"""The stdlib lexical (regex) extractor (task 3.3): the fallback for every language.

Every edge it makes is ``lexical``; it finds the same structure as the parsers on the
fixtures; and a language with no extractor is reported, never guessed."""

from __future__ import annotations

from pathlib import Path

import pytest
from graph_expected import (
    CSHARP_EDGES,
    CSHARP_NODES,
    JAVA_EDGES,
    JAVA_NODES,
    PHP_EDGES,
    PHP_NODES,
    TS_EDGES,
    TS_NODES,
)
from v2fakes import build_graph, edge_set, graph_ctx, node_set

from ares.blue.tools.code_graph import extract_lexical as lex

CASES = [("csharp", CSHARP_NODES, CSHARP_EDGES), ("java", JAVA_NODES, JAVA_EDGES),
         ("ts", TS_NODES, TS_EDGES), ("php", PHP_NODES, PHP_EDGES)]


@pytest.mark.parametrize("fixture,nodes,edges", CASES)
def test_the_lexical_extractor_finds_the_fixtures_structure(
        tmp_path: Path, fixture: str, nodes: list[tuple[str, str]],
        edges: list[tuple[str, str, str]]) -> None:
    cg = build_graph(graph_ctx(tmp_path, fixture=fixture), "regex")
    g = cg.graph
    assert node_set(g) == set(nodes) and edge_set(g) == set(edges)
    assert g.edges and all(e.confidence == "lexical" for e in g.edges)
    assert all(n.confidence == "lexical" for n in g.nodes.values())
    assert "regex" in cg.header() and "tree-sitter" not in cg.header()
    assert all(s.extractor == "regex" for s in g.langs.values())


def test_comments_and_strings_do_not_confuse_the_scanner(tmp_path: Path) -> None:
    src = ('public class A {\n'
           '    // class Fake { void ghost() {} }\n'
           '    private string s = "} { class Not {";\n'
           '    /* public void hidden() { } */\n'
           '    public int Real(int x) { return x + 1; }\n'
           '}\n')
    g = build_graph(graph_ctx(tmp_path, {"A.cs": src}), "regex").graph
    names = {n.name for n in g.nodes.values()}
    assert "Real" in names and not names & {"ghost", "hidden", "Fake", "Not"}


def test_masking_keeps_offsets_and_blanks_comments_and_strings() -> None:
    text = 'a = "x // y"  // z\nb = 1 /* c\nd */ e\n'
    masked = lex.mask(text, "csharp")
    assert len(masked) == len(text) and masked.count("\n") == text.count("\n")
    assert "x // y" not in masked and "z" not in masked and "c" not in masked.split("\n")[1][8:]
    assert masked.startswith('a = "') and "b = 1" in masked and "e" in masked


def test_route_registration_calls_chains_and_inline_literals_are_tagged() -> None:
    facts = lex.collect(
        "typescript",
        "router.put('/x/:id', auth, async (req, res) => {\n  db.query('UPDATE t SET a=1');\n"
        "});\napp.route('/p').get(h).post(g);\nconst z = svc.make<Doc>(1);\n", "r.ts")
    put = next(c for c in facts.calls if c.name == "put")
    assert put.qual == "router" and put.inline == [1] and put.args.startswith("'/x/:id'")
    route = next(c for c in facts.calls if c.name == "route")
    assert [n for n, _ in route.chain] == ["get", "post"]
    assert any(f.anon and f.line == 1 for f in facts.funcs)
    assert next(c for c in facts.calls if c.name == "query").fn == "r.ts:anon@1"
    make = next(c for c in facts.calls if c.name == "make")
    assert make.generics == "Doc" and make.assigned == "z"


def test_attributes_and_parameters_are_parsed_per_language() -> None:
    cs = lex.collect(
        "csharp", '[ApiController]\n[Route("api/x")]\npublic class C : ControllerBase\n'
        '{\n    [HttpPut("{id}")]\n    public IActionResult U(int id, '
        '[FromBody] Dto dto)\n    {\n        return Ok();\n    }\n}\n', "C.cs")
    assert [a.name for a in cs.classes[0].attrs] == ["ApiController", "Route"]
    assert cs.classes[0].bases == ["ControllerBase"]
    fn = cs.funcs[0]
    assert fn.attrs[0].name == "HttpPut" and fn.attrs[0].args == '"{id}"'
    assert [(p.type, p.name) for p in fn.params] == [("int", "id"), ("Dto", "dto")]
    assert fn.params[1].attrs[0].name == "FromBody"
    java = lex.collect("java", '@RestController\n@RequestMapping("/a")\npublic class J {\n'
                       '  @GetMapping("/{id}")\n  public D get(@PathVariable Long id) {\n'
                       '    return s.find(id);\n  }\n}\n', "J.java")
    assert java.funcs[0].attrs[0].name == "GetMapping" and java.funcs[0].ret == "D"
    assert java.funcs[0].params[0].type == "Long" and java.funcs[0].params[0].attrs[0].name == (
        "PathVariable")
    php = lex.collect("php", "<?php\nclass K extends Controller {\n  public function s(Req $r, "
                      "Doc $d): Doc {\n    return $d;\n  }\n}\n", "K.php")
    assert [(p.type, p.name) for p in php.funcs[0].params] == [("Req", "r"), ("Doc", "d")]
    assert php.funcs[0].ret == "Doc" and php.classes[0].bases == ["Controller"]


def test_a_class_and_a_method_that_span_lines_are_read(tmp_path: Path) -> None:
    src = ("export class Svc\n  extends Base\n  implements A, B\n{\n  async update(\n"
           "    id: string,\n    dto: Dto,\n  ): Promise<void> {\n    return this.r.save(id);\n"
           "  }\n}\n")
    facts = lex.collect("typescript", src, "s.ts")
    assert facts.classes[0].bases == ["Base", "A", "B"]
    fn = facts.funcs[0]
    assert fn.name == "update" and [p.name for p in fn.params] == ["id", "dto"]
    assert (fn.line, fn.end) == (5, 10) and fn.cls == "Svc"


def test_an_unindexed_language_gets_no_nodes(tmp_path: Path) -> None:
    g = build_graph(graph_ctx(tmp_path, {"main.go": "func Handler() {}\n"}), "regex").graph
    assert not g.nodes and g.not_indexed == {"go": 1}


# --- a bound on the lexical cost (QA, 2026-11-29) --------------------------------------------


def test_minified_and_oversized_files_are_not_read_lexically_and_the_build_stays_fast(
        tmp_path: Path) -> None:
    """Measured without tree-sitter: an 89 KB minified jQuery took 14 s and a 283 KB one more than
    100 s in the regex extractor, a 546 KB UMD library 66 s (0.1 to 0.6 s with tree-sitter). A
    build that reads a vendored bundle must not spend the run's wall time on it: the file is
    listed as unparsed, its neighbours are read, and the digest stays a function of the files."""
    import time

    minified = "!function(a){" + "".join(
        f"var f{i}=function(x){{return g{i}(x,h{i%9}(x))}};" for i in range(2500)) + "}(window);"
    big = "".join(f"function f{i}(x) {{\n  return g{i}(x);\n}}\n" for i in range(6000))
    assert len(minified) > 100_000 and "\n" not in minified and len(big) > 120_000
    files = {"static/jquery.min.js": minified, "static/lib.js": big,
             "app.js": "app.get('/a', handler);\nfunction handler(req, res) { return 1; }\n"}
    start = time.monotonic()
    cg = build_graph(graph_ctx(tmp_path, files), "regex")
    assert time.monotonic() - start < 5.0
    g = cg.graph
    js = g.langs["javascript"]
    assert g.status == "ok" and (js.seen, js.parsed) == (3, 1)
    assert "(1/3 files)" in cg.header()
    assert {n.path for n in g.nodes.values()} == {"app.js"}
    assert any(n.name == "handler" for n in g.nodes.values())
    again = build_graph(graph_ctx(tmp_path / "again", files), "regex").graph
    assert again.digest() == g.digest()


def test_ordinary_source_with_long_but_normal_lines_is_still_read(tmp_path: Path) -> None:
    line = "var s = '" + "x" * 400 + "';"
    files = {"a.js": f"{line}\nfunction ok() {{ return 1; }}\n"}
    g = build_graph(graph_ctx(tmp_path, files), "regex").graph
    assert g.langs["javascript"].parsed == 1 and any(n.name == "ok" for n in g.nodes.values())
