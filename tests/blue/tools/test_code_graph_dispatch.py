"""Hand-rolled dispatch (Blue v2.1, change F2): routes read off branches on the request path or
method, in every indexed language, by the stdlib ``ast``, tree-sitter and the regex fallback.

The fixtures below are small synthetic applications written for these tests. They dispatch by
comparing the path or method inside one handler (the shape the ordinary route conventions never
see), so before this change the graph had no route node for them and ``siblings`` and
``unguarded_routes`` had nothing to work with. No model, no network."""

from __future__ import annotations

from pathlib import Path

import pytest
from dispatch_fixtures import CS_SERVER, JAVA_SERVER, JS_SERVER, PHP_SERVER, PY_SERVER
from v2fakes import TS_INSTALLED, block_tree_sitter, build_graph, graph_ctx, q, query_tool, short

from ares.blue.tools.code_graph import dispatch, queries
from ares.blue.tools.code_graph.build import CodeGraph


def _line(src: str, text: str) -> int:
    return next(i for i, ln in enumerate(src.splitlines(), 1) if text in ln)


def _routes(g) -> dict[str, list[str]]:  # type: ignore[no-untyped-def]
    """route name -> the short names of the nodes it routes to."""
    return {n.name: sorted(short(e.dst) for e in g.out_edges(n.id, ("routes_to",)))
            for n in g.of_kind("route")}


def _reaches(g, route: str, callee: str) -> bool:  # type: ignore[no-untyped-def]
    node = next(n for n in g.of_kind("route") if n.name == route)
    return any(g.nodes[i].name == callee for i in queries.walk(g, node.id))


def _graph(tmp_path: Path, files: dict[str, str], mode: str = "auto", dispatch_on: bool = True):  # type: ignore[no-untyped-def]
    return build_graph(graph_ctx(tmp_path, files), mode, dispatch=dispatch_on).graph


# --- it is a switch, off by default ---------------------------------------------------------


def test_without_the_switch_the_graph_has_no_route_for_a_dispatcher(tmp_path: Path) -> None:
    g = _graph(tmp_path, {"app.py": PY_SERVER}, dispatch_on=False)
    assert g.of_kind("route") == []
    default = build_graph(graph_ctx(tmp_path / "d", {"app.py": PY_SERVER})).graph
    assert default.digest() == g.digest()  # the default is the round-3 behaviour, bit for bit


def test_the_graph_with_the_switch_is_deterministic(tmp_path: Path) -> None:
    one = _graph(tmp_path / "a", {"app.py": PY_SERVER})
    two = _graph(tmp_path / "b", {"app.py": PY_SERVER})
    assert one.digest() == two.digest()


# --- Python (ast) ---------------------------------------------------------------------------


def test_a_python_dispatcher_yields_one_route_per_branch_with_its_method(tmp_path: Path) -> None:
    g = _graph(tmp_path, {"app.py": PY_SERVER})
    assert set(_routes(g)) == {"GET /health", "GET /files/*", "GET /a", "GET /b", "POST /run",
                               "POST /notes"}
    assert _routes(g)["POST /run"] == ["Handler.do_POST[POST /run]"]
    route = next(n for n in g.of_kind("route") if n.name == "POST /run")
    assert route.framework == "dispatch" and route.confidence == "inferred"
    assert route.evidence == 'hand-rolled dispatch: self.path == "/run"'
    assert route.line == _line(PY_SERVER, 'self.path == "/run"')  # the evidence line


def test_a_route_reaches_what_its_branch_calls_and_not_what_a_sibling_branch_calls(
        tmp_path: Path) -> None:
    g = _graph(tmp_path, {"app.py": PY_SERVER})
    assert _reaches(g, "POST /run", "run_job")
    assert not _reaches(g, "POST /run", "save_note")
    assert _reaches(g, "POST /notes", "save_note")
    assert not _reaches(g, "POST /notes", "run_job")
    assert _reaches(g, "GET /a", "save_note") and _reaches(g, "GET /b", "save_note")
    assert not _reaches(g, "GET /health", "save_note")


def test_the_branch_function_is_a_handler_node_with_the_branch_lines(tmp_path: Path) -> None:
    g = _graph(tmp_path, {"app.py": PY_SERVER})
    branch = next(n for n in g.nodes.values() if n.name == "do_POST[POST /notes]")
    start = _line(PY_SERVER, 'self.path == "/notes"')
    assert branch.kind == "handler" and (branch.line, branch.end) == (start, start + 2)
    whole = next(n for n in g.nodes.values() if n.name == "do_POST" and n.kind == "symbol")
    assert whole.line < branch.line <= branch.end <= whole.end  # the dispatcher is still there


def test_a_negated_or_unrelated_condition_is_not_a_route(tmp_path: Path) -> None:
    src = '''import os


def check(path, mode, request):
    if path != "/ok":
        return 1
    if path not in ("/a", "/b"):
        return 2
    if mode == "/x":
        return 3
    if os.path.exists("/tmp/x"):
        return 4
    if request.name == "/n":
        return 5
    return 0
'''
    assert _graph(tmp_path, {"c.py": src}).of_kind("route") == []


def test_python_regexes_on_the_path_become_templates_also_through_a_match_variable(
        tmp_path: Path) -> None:
    src = '''import re


class H:
    def do_GET(self):
        m = re.match(r"^/items/(\\d+)$", self.path)
        if m:
            fetch_item(m.group(1))
        elif re.fullmatch(r"/docs/(?P<name>[a-z]+)", self.path):
            fetch_doc(self.path)


def fetch_item(i):
    return i


def fetch_doc(p):
    return p
'''
    g = _graph(tmp_path, {"h.py": src})
    assert set(_routes(g)) == {"GET /items/{param}", "GET /docs/{name}"}
    assert _reaches(g, "GET /items/{param}", "fetch_item")


def test_a_match_statement_on_the_path_and_a_split_path_are_read(tmp_path: Path) -> None:
    src = '''def app(environ):
    path = environ["PATH_INFO"]
    method = environ["REQUEST_METHOD"]
    match path:
        case "/ping":
            return pong()
        case "/echo" | "/say":
            return say(environ)
    parts = path.strip("/").split("/")
    if parts[0] == "users" and method == "DELETE":
        return drop(parts[1])


def pong():
    return 1


def say(e):
    return e


def drop(x):
    return x
'''
    g = _graph(tmp_path, {"w.py": src})
    assert set(_routes(g)) == {"ANY /ping", "ANY /echo", "ANY /say", "DELETE /users"}
    assert _reaches(g, "ANY /say", "say") and _reaches(g, "DELETE /users", "drop")


def test_an_inline_branch_and_a_nested_method_then_path_are_read(tmp_path: Path) -> None:
    src = '''class H:
    def handle(self):
        if self.command == "POST":
            if self.path == "/a":
                go_a()
            if self.path == "/b": return go_b()
        if self.command == "GET" and self.path == "/c":
            go_c()


def go_a():
    return 1


def go_b():
    return 2


def go_c():
    return 3
'''
    g = _graph(tmp_path, {"h.py": src})
    assert set(_routes(g)) == {"POST /a", "POST /b", "GET /c"}
    assert _reaches(g, "POST /b", "go_b") and not _reaches(g, "POST /b", "go_a")


def test_access_checks_before_a_branch_or_in_it_guard_its_route_and_helpers_do_not(
        tmp_path: Path) -> None:
    src = '''class H:
    def do_POST(self):
        self.ensure_directory()
        user = self.authenticate()
        if self.path == "/one":
            do_one()
        elif self.path == "/two":
            require_admin(user)
            do_two()
        self.cleanup()


def require_admin(user):
    return user


def do_one():
    return 1


def do_two():
    return 2
'''
    g = _graph(tmp_path, {"h.py": src})
    by_route = {n.name: sorted((x.guard_kind, x.name) for e in g.out_edges(n.id, ("guarded_by",))
                               if (x := g.nodes[e.dst]))
                for n in g.of_kind("route")}
    assert by_route["POST /one"] == [("authn", "authenticate")]
    assert by_route["POST /two"] == [("authn", "authenticate"), ("authz", "require_admin")]


def test_a_dict_of_paths_to_handlers_is_a_route_table(tmp_path: Path) -> None:
    src = '''ROUTES = {
    "/status": status,
    "POST /upload": upload_file,
}
CONFIG = {"/data/dir": "x", "mode": handler_name}


def status(req):
    return 1


def upload_file(req):
    return open(req.name, "w")
'''
    g = _graph(tmp_path, {"t.py": src})
    assert _routes(g) == {"ANY /status": ["status"], "POST /upload": ["upload_file"]}


def test_an_unparsable_python_file_falls_back_to_the_lexical_extractor(tmp_path: Path) -> None:
    src = PY_SERVER + "\n    def broken(:\n"
    cg = build_graph(graph_ctx(tmp_path, {"app.py": src}), dispatch=True)
    assert "python: regex" in cg.header()
    assert "POST /run" in _routes(cg.graph) and "GET /health" in _routes(cg.graph)


# --- the other languages: tree-sitter and the regex fallback ---------------------------------

JS_ROUTES = {"GET /status", "POST /report", "ANY /static/*", "ANY /one", "ANY /two", "ANY /three",
             "ANY /legacy", "ANY /old"}
CS_ROUTES = {"GET /ping", "POST /admin*", "ANY /x", "ANY /y"}
JAVA_ROUTES = {"GET /items", "DELETE /items/*"}
PHP_ROUTES = {"POST /login", "ANY /admin/purge", "ANY /users"}


@pytest.fixture(params=["tree-sitter", "regex"])
def mode(request, monkeypatch):  # type: ignore[no-untyped-def]
    if request.param == "regex":
        block_tree_sitter(monkeypatch)
        return "regex"
    if not TS_INSTALLED:
        pytest.skip("the tree-sitter extra is not installed")
    return "auto"


def test_javascript_dispatch_with_a_listener_a_switch_and_a_table(tmp_path: Path, mode: str
                                                                   ) -> None:
    g = _graph(tmp_path, {"server.js": JS_SERVER}, mode)
    assert set(_routes(g)) == JS_ROUTES
    anon = _line(JS_SERVER, "http.createServer(")
    assert _routes(g)["POST /report"] == [f"anon@{anon}[POST /report]"]  # a handler of its own
    assert _routes(g)["ANY /two"] == _routes(g)["ANY /three"]  # a fall-through label
    assert _routes(g)["ANY /legacy"] == ["legacyHandler"]  # a table entry reaches the named fn
    assert _reaches(g, "POST /report", "runReport") and not _reaches(g, "GET /status",
                                                                     "runReport")
    assert _reaches(g, "ANY /one", "runReport")


def test_csharp_dispatch_with_a_listener_and_a_switch(tmp_path: Path, mode: str) -> None:
    g = _graph(tmp_path, {"Server.cs": CS_SERVER}, mode)
    assert set(_routes(g)) == CS_ROUTES
    assert _routes(g)["GET /ping"] == ["Server.Handle[GET /ping]"]
    if mode == "auto":  # the regex fallback mistakes a call statement for a declaration
        assert _reaches(g, "ANY /x", "Respond")
        assert _reaches(g, "POST /admin*", "Purge") and not _reaches(g, "GET /ping", "Purge")


def test_java_dispatch_with_equals_and_a_method_test(tmp_path: Path, mode: str) -> None:
    g = _graph(tmp_path, {"Dispatcher.java": JAVA_SERVER}, mode)
    assert set(_routes(g)) == JAVA_ROUTES
    if mode == "auto":
        assert _reaches(g, "DELETE /items/*", "removeItem")
        assert not _reaches(g, "GET /items", "removeItem")


def test_php_dispatch_with_server_keys_and_an_exploded_path(tmp_path: Path, mode: str) -> None:
    g = _graph(tmp_path, {"index.php": PHP_SERVER}, mode)
    assert set(_routes(g)) == PHP_ROUTES
    assert _reaches(g, "POST /login", "do_login")
    assert _reaches(g, "ANY /users", "show_user")
    assert _reaches(g, "ANY /admin/purge", "purge_all") and not _reaches(
        g, "POST /login", "purge_all")


# --- what the extractor does not do ------------------------------------------------------------


def test_a_framework_route_is_not_doubled(tmp_path: Path) -> None:
    flask = '''from flask import Flask

app = Flask(__name__)


@app.get("/items")
def items():
    return list_items()


def list_items():
    return []
'''
    with_it = _graph(tmp_path / "a", {"a.py": flask})
    without = _graph(tmp_path / "b", {"a.py": flask}, dispatch_on=False)
    assert set(_routes(with_it)) == set(_routes(without)) == {"GET /items"}


def _analyse(text: str, lang: str = "javascript") -> dispatch.Cond:
    from ares.blue.tools.code_graph.extract_lexical import mask

    return dispatch.analyse(text, mask(text, lang))


def test_text_that_only_looks_like_a_condition_is_ignored() -> None:
    assert _analyse('a === "/x"').relevant is False  # `a` is not a path
    assert _analyse("flag").relevant is False
    assert _analyse('req.url !== "/x"').relevant is False  # a negation is a guard
    assert _analyse('!(req.url === "/x")').relevant is False
    assert _analyse('req.url === "/x"').paths == ["/x"]
    both = _analyse('(req.method === "POST") && (req.url === "/x" || req.url === "/y")')
    assert both.methods == ["POST"] and both.paths == ["/x", "/y"]
    assert _analyse("self.path in ('/a', '/b')", "python").paths == ["/a", "/b"]
    assert _analyse("'/a' in self.path", "python").paths == ["*/a*"]
    assert _analyse("not self.path.startswith('/pub')", "python").relevant is False


def test_comments_and_strings_never_make_a_route(tmp_path: Path) -> None:
    js = '''function f(req, res) {
  // if (req.url === '/commented') { go(); }
  const s = "if (req.url === '/in-string') { go(); }";
  /* if (req.url === '/block') { go(); } */
  go(s);
}
function go(x) { return x; }
'''
    assert _graph(tmp_path, {"f.js": js}).of_kind("route") == []


def test_a_pathological_file_does_not_blow_the_caps_or_crash(tmp_path: Path) -> None:
    branches = "\n".join(f'    elif self.path == "/r{i}":\n        go({i})' for i in range(400))
    src = (f'class H:\n    def do_GET(self):\n        if self.path == "/start":\n'
           f'        pass\n{branches}\n\n\ndef go(i):\n    return i\n')
    g = _graph(tmp_path, {"big.py": src.replace("        pass", "            pass")})
    cap = dispatch.MAX_LEAVES_PER_FUNC * dispatch.MAX_ROUTES_PER_LEAF
    assert 0 < len(g.of_kind("route")) <= cap
    unbalanced = 'function f(req) {\n  if (req.url === "/x" {\n    go();\n'
    assert _graph(tmp_path / "u", {"u.js": unbalanced}).of_kind("route") == []


# --- the queries now have something to work with ----------------------------------------------


def test_unguarded_routes_and_siblings_work_on_a_dispatcher(tmp_path: Path) -> None:
    ctx = graph_ctx(tmp_path, {"app.py": PY_SERVER})
    cg = CodeGraph(ctx, dispatch=True)
    cg.build()
    from ares.blue.tools.graph_query import graph_query_tool

    tool = graph_query_tool(ctx, cg)
    out = q(tool, kind="unguarded_routes", sink="run_job", guard_kinds=["authz", "ownership"]).text
    assert "POST /run" in out and "path: POST /run -> do_POST[POST /run] -> run_job" in out
    assert "(no rows)" in q(tool, kind="unguarded_routes", sink="run_job").text  # authn counts
    out = q(tool, kind="unguarded_routes", sink="save_note", guard_kinds=["authz"]).text
    assert "GET /a" in out and "GET /b" in out and "POST /notes" not in out
    sib = q(tool, kind="siblings", route="GET /a").text
    assert "POST /notes" not in sib or "differs" in sib  # a read route has no write sibling
    found = q(tool, kind="find", node_kind="route").text
    assert "POST /run" in found and "GET /health" in found


def test_the_graph_query_tool_lists_the_routes_by_name(tmp_path: Path) -> None:
    tool = query_tool(graph_ctx(tmp_path, {"app.py": PY_SERVER}), dispatch=True)[0]
    out = q(tool, kind="find", name="/notes", node_kind="route").text
    assert "route  POST /notes  (inferred)" in out


def test_a_minified_or_huge_function_is_not_read(tmp_path: Path) -> None:
    long_line = 'if (req.url === "/x") { go(); } ' * 120  # one 3,800-character line
    huge = "function f(req) {\n" + long_line + "\n}\nfunction go() { return 1; }\n"
    assert max(map(len, huge.split("\n"))) > dispatch.MAX_LINE_CHARS
    assert _graph(tmp_path, {"min.js": huge}).of_kind("route") == []
    ordinary = "function f(req) {\n  if (req.url === '/x') { go(); }\n}\nfunction go() {}\n"
    assert set(_routes(_graph(tmp_path / "ok", {"f.js": ordinary}))) == {"ANY /x"}


def test_a_table_route_is_not_guarded_by_a_module_level_call(tmp_path: Path) -> None:
    src = '''require_login()
ROUTES = {
    "/a": handle_a,
    "/b": handle_b,
}


def handle_a(r):
    return 1


def handle_b(r):
    return 2
'''
    g = _graph(tmp_path, {"t.py": src})
    assert set(_routes(g)) == {"ANY /a", "ANY /b"}
    assert not any(g.out_edges(n.id, ("guarded_by",)) for n in g.of_kind("route"))


# --- more shapes ----------------------------------------------------------------------------------


def test_a_front_controller_at_the_top_level_of_a_php_file_is_a_dispatcher(tmp_path: Path,
                                                                            mode: str) -> None:
    src = '''<?php
switch ($_SERVER['REQUEST_URI']) {
    case '/one':
        run_one();
        break;
    case '/two':
        run_two();
        break;
}
function run_one() { return 1; }
function run_two() { return 2; }
function inside() {
    switch ($_SERVER['REQUEST_URI']) {
        case '/three':
            run_one();
            break;
    }
}
'''
    g = _graph(tmp_path, {"index.php": src}, mode)
    assert _routes(g) == {"ANY /one": ["<module>[ANY /one]"], "ANY /two": ["<module>[ANY /two]"],
                          "ANY /three": ["inside[ANY /three]"]}  # a branch is in ONE function
    if mode == "auto":
        assert _reaches(g, "ANY /one", "run_one") and not _reaches(g, "ANY /one", "run_two")
        assert _reaches(g, "ANY /two", "run_two")


def test_wsgi_keys_tuple_tables_and_a_urlparse_path(tmp_path: Path) -> None:
    src = '''from urllib.parse import urlparse


def application(environ, start_response):
    path = environ.get("PATH_INFO", "/")
    method = environ["REQUEST_METHOD"]
    if method == "POST" and path == "/api/upload":
        return upload(environ)
    if path.startswith("/api/items/") and method == "DELETE":
        return delete_item(path.split("/")[-1])
    return None


class Handler:
    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/echo":
            return self.reply(self.rfile.read())
        elif parsed.path in ("/api/a", "/api/b"):
            return self.reply(b"x")

    def reply(self, b):
        return b


TABLE = {("GET", "/t1"): get_t1, ("POST", "/t2"): post_t2}


def upload(e):
    return 1


def delete_item(i):
    return 2


def get_t1(r):
    return 3


def post_t2(r):
    return 4
'''
    g = _graph(tmp_path, {"w.py": src})
    assert set(_routes(g)) == {"POST /api/upload", "DELETE /api/items/*", "POST /api/echo",
                               "POST /api/a", "POST /api/b", "GET /t1", "POST /t2"}
    assert _routes(g)["GET /t1"] == ["get_t1"] and _routes(g)["POST /t2"] == ["post_t2"]
    assert _reaches(g, "POST /api/upload", "upload") and not _reaches(
        g, "POST /api/upload", "delete_item")


def test_regular_expressions_in_each_language_are_path_templates(tmp_path: Path, mode: str
                                                                  ) -> None:
    ts = '''export function serve(req, res, db) {
  const m = req.url.match(/^\\/users\\/(\\d+)$/);
  if (m) {
    db.update(m[1]);
  } else if (/^\\/files\\/(.+)$/.test(req.url)) {
    db.read(req.url);
  }
}
'''
    java = '''public class R {
    void route(String path, String method) {
        if (method.equals("POST") && path.matches("/users/\\\\d+")) {
            doA();
        }
    }
    void doA() { }
}
'''
    g = _graph(tmp_path / "ts", {"r.ts": ts}, mode)
    assert set(_routes(g)) == {"ANY /users/{param}", "ANY /files/{param}"}
    g = _graph(tmp_path / "java", {"R.java": java}, mode)
    assert set(_routes(g)) == {"POST /users/{param}"}
