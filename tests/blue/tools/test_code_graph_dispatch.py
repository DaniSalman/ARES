"""Hand-rolled dispatch (Blue v2.1, change F2): routes read off branches on the request path or
method, in every indexed language, by the stdlib ``ast``, tree-sitter and the regex fallback.

The fixtures below are small synthetic applications written for these tests. They dispatch by
comparing the path or method inside one handler (the shape the ordinary route conventions never
see), so before this change the graph had no route node for them and ``siblings`` and
``unguarded_routes`` had nothing to work with. No model, no network."""

from __future__ import annotations

from pathlib import Path

import pytest
from v2fakes import TS_INSTALLED, block_tree_sitter, build_graph, graph_ctx, q, query_tool, short

from ares.blue.tools.code_graph import dispatch, queries
from ares.blue.tools.code_graph.build import CodeGraph

PY_SERVER = '''import subprocess
import sqlite3
from http.server import BaseHTTPRequestHandler


def run_job(cmd):
    return subprocess.run(cmd, shell=True)


def save_note(owner, text):
    db = sqlite3.connect("x.db")
    db.execute("insert into notes values (?, ?)", (owner, text))


def require_admin(user):
    if user != "root":
        raise PermissionError()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
        elif self.path.startswith("/files/"):
            data = open("/srv" + self.path).read()
            self.wfile.write(data.encode())
        elif self.path in ("/a", "/b"):
            save_note("x", "y")

    def do_POST(self):
        user = self.authenticate()
        if self.path == "/run":
            run_job(self.rfile.read())
        elif self.path == "/notes":
            require_admin(user)
            save_note(user, "t")
        else:
            self.send_response(404)
'''

JS_SERVER = '''const http = require('http');
const { exec } = require('child_process');
const fs = require('fs');

function runReport(name) {
  return exec('report ' + name);
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://x');
  if (req.method === 'GET' && url.pathname === '/status') {
    res.end('ok');
  } else if (req.method === 'POST' && url.pathname === '/report') {
    runReport(url.searchParams.get('name'));
    res.end('done');
  } else if (url.pathname.startsWith('/static/')) {
    fs.readFile('.' + url.pathname, (e, d) => res.end(d));
  }
});

function handleSwitch(req, res) {
  switch (req.url) {
    case '/one':
      runReport('1');
      break;
    case '/two':
    case '/three':
      fs.unlinkSync('x');
      break;
    default:
      res.end();
  }
}

const routes = {
  '/legacy': legacyHandler,
  '/old': oldHandler,
};
function legacyHandler(req, res) { exec('legacy'); }
function oldHandler(req, res) { res.end('old'); }
server.listen(8000);
'''

CS_SERVER = '''using System.Net;

public class Server
{
    public void Handle(HttpListenerContext ctx)
    {
        var path = ctx.Request.Url.AbsolutePath;
        if (path == "/ping" && ctx.Request.HttpMethod == "GET")
        {
            Respond(ctx, "pong");
        }
        else if (path.StartsWith("/admin") && ctx.Request.HttpMethod == "POST")
        {
            Purge(path);
        }
        switch (path)
        {
            case "/x":
                Respond(ctx, "x");
                break;
            case "/y":
                Purge("y");
                break;
        }
    }

    void Respond(HttpListenerContext c, string s)
    {
        c.Response.Close();
    }

    void Purge(string s)
    {
        System.IO.File.Delete(s);
    }
}
'''

JAVA_SERVER = '''import com.sun.net.httpserver.HttpExchange;

public class Dispatcher {
    public void handle(HttpExchange ex) throws java.io.IOException {
        String path = ex.getRequestURI().getPath();
        String method = ex.getRequestMethod();
        if ("/items".equals(path) && "GET".equals(method)) {
            listItems(ex);
        } else if (path.startsWith("/items/") && method.equals("DELETE")) {
            removeItem(ex);
        }
    }

    void listItems(HttpExchange ex) {
        ex.close();
    }

    void removeItem(HttpExchange ex) {
        Runtime.getRuntime().exec("rm x");
    }
}
'''

PHP_SERVER = '''<?php
function route() {
    $uri = parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH);
    $method = $_SERVER['REQUEST_METHOD'];
    if ($uri === '/login' && $method === 'POST') {
        do_login();
    } elseif ($uri === '/admin/purge') {
        purge_all();
    }
    $parts = explode('/', trim($uri, '/'));
    if ($parts[0] == 'users') {
        show_user($parts);
    }
}
function do_login() { return 1; }
function purge_all() { return shell_exec('purge'); }
function show_user($p) { return $p; }
'''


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
