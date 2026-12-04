"""Touched-route resolver (task 3.4; spec "Functional tests on touched routes")."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.eval.blue.cases import Location, RouteTarget
from ares.eval.blue.routes import RouteMapError, RouteResolver

APP = """\
'use strict';
// header comment
function owns(user, doc) {
  return true; // sink
}

function loadDoc(req, id) {
  const doc = db.get(id);
  return owns(req.user, doc) ? doc : null;
}

const getDoc = (req, res) => {
  res.json(loadDoc(req, req.params.id));
};

const exportDoc = async (req, res) => {
  res.send(JSON.stringify(loadDoc(req, req.params.id)));
};

function share(req, res) {
  if (owns(req.user, req.body)) { res.send('ok'); }
}

function health(req, res) { res.send('up'); }

const server = http.createServer((req, res) => {
  if (req.url === '/api/legacy') {
    res.end('{ not a brace }');
  }
});
"""

ROUTES = {
    "GET /docs/:id": RouteTarget(file="app.js", symbol="getDoc"),
    "GET /export/:id": RouteTarget(file="app.js", symbol="exportDoc"),
    "POST /share": RouteTarget(file="app.js", symbol="share"),
    "GET /health": RouteTarget(file="app.js", symbol="health"),
    "GET /api/legacy": RouteTarget(file="app.js", symbol="'/api/legacy'"),
}
SINK = [Location(file="app.js", start=4, end=4)]


def _diff(line: int, old: str, new: str) -> str:
    return f"--- a/app.js\n+++ b/app.js\n@@ -{line},1 +{line},1 @@\n-{old}\n+{new}\n"


@pytest.fixture
def resolver(tmp_path: Path) -> RouteResolver:
    (tmp_path / "app.js").write_text(APP)
    return RouteResolver(tmp_path, ROUTES)


def test_shared_helper_edit_touches_every_caller(resolver: RouteResolver) -> None:
    res = resolver.resolve(_diff(4, "  return true; // sink", "  return doc.owner === user;"),
                           SINK)
    assert res.touched == {"GET /docs/:id", "GET /export/:id", "POST /share"}
    assert res.vulnerable == res.touched


def test_handler_edit_touches_only_its_route(resolver: RouteResolver) -> None:
    res = resolver.resolve(_diff(13, "  res.json(loadDoc(req, req.params.id));",
                                 "  res.json(loadDoc(req, +req.params.id));"), SINK)
    assert res.touched == {"GET /docs/:id"}
    assert res.to_test == {"GET /docs/:id", "GET /export/:id", "POST /share"}


def test_comment_edit_touches_no_route(resolver: RouteResolver) -> None:
    res = resolver.resolve(_diff(2, "// header comment", "// edited"), SINK)
    assert res.touched == frozenset()


def test_literal_symbol_covers_inline_block(resolver: RouteResolver) -> None:
    span = resolver.routes["GET /api/legacy"]
    assert (span.start, span.end) == (27, 29)  # braces inside strings are ignored
    res = resolver.resolve(_diff(28, "    res.end('{ not a brace }');", "    res.end('x');"),
                           SINK)
    assert res.touched == {"GET /api/legacy"}


def test_test_files_and_new_files_touch_nothing(resolver: RouteResolver) -> None:
    diff = ("--- a/test/app.test.js\n+++ b/test/app.test.js\n@@ -1,1 +1,1 @@\n-a\n+b\n"
            "--- /dev/null\n+++ b/lib/new.js\n@@ -0,0 +1 @@\n+x\n")
    assert resolver.resolve(diff, SINK).touched == frozenset()


def test_unresolvable_route_map(tmp_path: Path) -> None:
    (tmp_path / "app.js").write_text(APP)
    with pytest.raises(RouteMapError, match="not found"):
        RouteResolver(tmp_path, {"GET /x": RouteTarget(file="app.js", symbol="nope")})
    r = RouteResolver(tmp_path, {"GET /health": ROUTES["GET /health"]})
    with pytest.raises(RouteMapError, match="sink"):
        r.resolve("", SINK)


def test_python_definitions(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "def can_read(u, d):\n    return True\n\n\ndef get_doc(h, i):\n"
        "    if can_read(h, i):\n        return 1\n    return 0\n"
    )
    r = RouteResolver(tmp_path, {"GET /d": RouteTarget(file="app.py", symbol="get_doc")})
    res = r.resolve("--- a/app.py\n+++ b/app.py\n@@ -2,1 +2,1 @@\n-    return True\n+    x\n",
                    [Location(file="app.py", start=2, end=2)])
    assert res.touched == res.vulnerable == {"GET /d"}
