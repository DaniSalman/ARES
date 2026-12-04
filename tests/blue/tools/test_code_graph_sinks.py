"""The report-independent sink inventory (Blue v2.1, change F1a): the callee classifier and the
inventory over a graph. Structure only: a row is a call site with that name, never a finding."""

from __future__ import annotations

from pathlib import Path

import pytest
from dispatch_fixtures import PY_SERVER
from v2fakes import build_graph, graph_ctx

from ares.blue.tools.code_graph import sinks


@pytest.mark.parametrize(("name", "qual", "cls"), [
    ("run", "subprocess", "command-exec"), ("Popen", "subprocess", "command-exec"),
    ("system", "os", "command-exec"), ("exec", "", "command-exec"),
    ("exec", "child_process", "command-exec"), ("execSync", "", "command-exec"),
    ("eval", "", "command-exec"), ("shell_exec", "", "command-exec"),
    ("exec", "db", "sql"), ("execute", "cursor", "sql"), ("query", "db", "sql"),
    ("FromSqlRaw", "ctx.Items", "sql"), ("raw", "knex", "sql"),
    ("open", "", "file-path"), ("join", "os.path", "file-path"), ("remove", "os", "file-path"),
    ("send_file", "", "file-path"), ("readFileSync", "fs", "file-path"),
    ("ReadAllText", "File", "file-path"), ("file_get_contents", "", "file-path"),
    ("loads", "pickle", "deserialization"), ("load", "yaml", "deserialization"),
    ("unserialize", "", "deserialization"), ("parse", "etree", "deserialization"),
    ("Create", "XmlReader", "deserialization"), ("Load", "XDocument", "deserialization"),
    ("newInstance", "DocumentBuilderFactory", "deserialization"),
    ("newInstance", "SAXParserFactory", "deserialization"),
    ("render_template_string", "", "templating"), ("Template", "jinja2", "templating"),
    ("mark_safe", "", "templating"),
    ("get", "requests", "outbound-request"), ("urlopen", "urllib.request", "outbound-request"),
    ("fetch", "", "outbound-request"), ("GetAsync", "client", "outbound-request"),
    ("md5", "hashlib", "crypto"), ("random", "random", "crypto"), ("verify", "jwt", "crypto"),
    ("compare_digest", "hmac", "crypto"),
    ("require_admin", "", "access-check"), ("is_owner", "self", "access-check"),
    ("login_required", "", "access-check"),
    ("write_text", "self.helper", "file-path"), ("read_bytes", "path", "file-path"),
    ("exec_module", "spec.loader", "command-exec"),
    ("spec_from_file_location", "importlib.util", "command-exec"),
])
def test_the_callees_of_each_class_are_recognised(name: str, qual: str, cls: str) -> None:
    assert sinks.classify(name, qual) == cls
    assert cls in sinks.CLASSES and cls in sinks.SEARCH_HINTS


@pytest.mark.parametrize(("name", "qual"), [
    ("Create", "Order"), ("newInstance", "Thread"), ("Load", "Config"),
    ("get", "self.cache"), ("query", "self"), ("write", "self.wfile"), ("join", "self.items"),
    ("compile", "re"), ("ensure_directory", ""), ("append", "rows"), ("print", ""),
    ("load", "json"), ("run", "self"), ("start", "thread"), ("read", "reader"),
])
def test_ordinary_calls_are_not_sinks(name: str, qual: str) -> None:
    assert sinks.classify(name, qual) is None


def _rows(tmp_path: Path, files: dict[str, str], **kw):  # type: ignore[no-untyped-def]
    cg = build_graph(graph_ctx(tmp_path, files), dispatch=True)
    return sinks.inventory(cg.graph, **kw)


def test_the_inventory_lists_each_class_with_the_routes_that_reach_it(tmp_path: Path) -> None:
    rows = _rows(tmp_path, {"app.py": PY_SERVER})
    by = {(r.cls, r.site.name): sorted(n.name for n in r.routes) for r in rows}
    assert by[("command-exec", "run")] == ["POST /run"]
    assert by[("sql", "execute")] == ["GET /a", "GET /b", "POST /notes"]
    assert by[("file-path", "open")] == ["GET /files/*"]
    assert ("access-check", "authenticate") in by and ("access-check", "require_admin") in by
    assert sinks.counts(rows)["command-exec"] == 1


def test_a_sink_no_route_reaches_is_listed_after_the_reachable_ones(tmp_path: Path) -> None:
    src = PY_SERVER + "\n\ndef orphan(x):\n    return subprocess.check_output(x)\n"
    rows = _rows(tmp_path, {"app.py": src})
    orphan = next(r for r in rows if r.fn.name == "orphan")
    assert orphan.cls == "command-exec" and orphan.routes == ()
    first_unreached = next(i for i, r in enumerate(rows) if not r.routes)
    assert all(r.routes for r in rows[:first_unreached])
    assert all(not r.routes for r in rows[first_unreached:])


def test_filters_by_class_and_by_path_and_tests_are_left_out(tmp_path: Path) -> None:
    files = {"app.py": PY_SERVER, "lib/util.py": "import os\n\n\ndef rm(p):\n    os.remove(p)\n",
             "tests/test_app.py": "import subprocess\n\n\ndef test_x():\n    subprocess.run('x')\n"}
    all_rows = _rows(tmp_path, files)
    assert not any(r.fn.path.startswith("tests/") for r in all_rows)
    assert {r.cls for r in _rows(tmp_path / "c", files, sink_class="command-exec")} == {
        "command-exec"}
    only = _rows(tmp_path / "p", files, path="lib")
    assert [(r.cls, r.site.name) for r in only] == [("file-path", "remove")]
    assert any(r.fn.path.startswith("tests/") for r in _rows(tmp_path / "t", files,
                                                             include_tests=True))


def test_the_inventory_is_deterministic(tmp_path: Path) -> None:
    a = [(r.cls, r.fn.id, r.site.line) for r in _rows(tmp_path / "a", {"app.py": PY_SERVER})]
    b = [(r.cls, r.fn.id, r.site.line) for r in _rows(tmp_path / "b", {"app.py": PY_SERVER})]
    assert a == b and a


def test_an_empty_graph_has_an_empty_inventory(tmp_path: Path) -> None:
    assert _rows(tmp_path, {"a.py": "x = 1\n"}) == []
