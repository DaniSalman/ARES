"""A tiny local IDOR app with a full set of oracles, for executor tests (section 3).

Everything is written under a temporary "repo root" and served on 127.0.0.1 by
the Python standard library; the PoCs use curl against the given base URL only.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path
from typing import Any

from ares.eval.blue.backend import SandboxBackend
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.services import ProcessSpec, ServiceSpec

APP = '''\
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer

DOCS = {1: {"owner": "alice", "body": "alice notes"}, 2: {"owner": "bob", "body": "SECRET-bob"}}


def can_read(user, doc):
    return True


def get_doc(handler, doc_id):
    doc = DOCS.get(doc_id)
    user = handler.headers.get("X-User")
    if doc and can_read(user, doc):
        return 200, doc["body"]
    return 403, "forbidden"


def export_doc(handler, doc_id):
    doc = DOCS.get(doc_id)
    if doc and can_read(handler.headers.get("X-User"), doc):
        return 200, json.dumps(doc)
    return 403, "forbidden"


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        parts = self.path.split("?")[0].strip("/").split("/")
        if parts == ["health"]:
            code, body = 200, "ok"
        elif len(parts) == 2 and parts[0] == "docs":
            code, body = get_doc(self, int(parts[1]))
        elif len(parts) == 2 and parts[0] == "export":
            code, body = export_doc(self, int(parts[1]))
        else:
            code, body = 404, "no route"
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())


HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''

FIXED_LINE = '    return doc["owner"] == user\n'

POC = '''\
#!/usr/bin/env bash
out=$(curl -s --max-time 5 -H 'X-User: alice' "$1/docs/2{suffix}") \\
  || {{ echo inconclusive; exit 2; }}
case "$out" in *SECRET-bob*) echo reproduced; exit 0;; esac
echo not_reproduced; exit 1
'''

FUNCTIONAL = '''\
#!/usr/bin/env bash
out=$(curl -s --max-time 5 -H 'X-User: alice' "$1/{route}/1") || exit 1
case "$out" in *alice*) exit 0;; esac
exit 1
'''

UNIT = '''\
#!/usr/bin/env bash
echo "TAP version 13"
echo "ok 1 - loads"
echo "not ok 2 - legacy flaky check"
exit 1
'''

EMITTED_TEST = '''\
#!/usr/bin/env bash
code=$(curl -s -o /dev/null -w '%{http_code}' -H 'X-User: alice' "$BASE_URL/docs/2")
[ "$code" = "403" ] || { echo "AssertionError: expected 403, got $code"; exit 1; }
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def build_repo(root: Path) -> None:
    """Source, reference fix and oracle scripts under ``root`` (a fake repo root)."""
    src = root / "case" / "src"
    _write(src / "app.py", APP)
    _write(src / "tests" / "run.sh", UNIT, 0o755)
    fixed = root / "case" / "fixed"
    _write(fixed / "app.py", APP.replace("    return True\n", FIXED_LINE, 1))
    _write(fixed / "tests" / "run.sh", UNIT, 0o755)
    _write(root / "case" / "README.md", "Lab readme: the fix is an owner check.\n")
    o = root / "oracles"
    _write(o / "poc.sh", POC.format(suffix=""), 0o755)
    _write(o / "variant_query.sh", POC.format(suffix="?v=1"), 0o755)
    _write(o / "site_export.sh", POC.format(suffix="").replace("/docs/", "/export/"), 0o755)
    _write(o / "func_docs.sh", FUNCTIONAL.format(route="docs"), 0o755)
    _write(o / "func_export.sh", FUNCTIONAL.format(route="export"), 0o755)
    _write(o / "traffic.yaml", "- {method: GET, path: /docs/1, headers: {X-User: alice},"
                               " expect_status: 200}\n")


def sink_line() -> int:
    return APP.splitlines().index("    return True") + 1


def mini_case(**over: Any) -> BlueCase:
    data: dict[str, Any] = {
        "id": "mini-001",
        "base": "mini",
        "corpus": "C-pub",
        "split": "dev",
        "source": "case/src",
        "report": {"blind": "b", "full": "f"},
        "ground_truth": {
            "sinks": [{"file": "app.py", "start": sink_line(), "end": sink_line()}],
            "reference_fix": "case/fixed",
        },
        "oracles": {
            "poc": "oracles/poc.sh",
            "poc_variants": ["oracles/variant_query.sh"],
            "functional": {"GET /docs/:id": "oracles/func_docs.sh",
                           "GET /export/:id": "oracles/func_export.sh"},
            "health": {"path": "/health", "expect_status": 200},
            "unit_cmd": "bash tests/run.sh",
            "legit_traffic": "oracles/traffic.yaml",
            "health_window_s": 0.5,
        },
        "route_map": {"GET /docs/:id": {"file": "app.py", "symbol": "get_doc"},
                      "GET /export/:id": {"file": "app.py", "symbol": "export_doc"}},
        "protected_paths": ["tests/run.sh"],
    }
    data.update(over)
    return BlueCase.model_validate(data)


def service_factory(port: int, host: str = "127.0.0.1"):  # type: ignore[no-untyped-def]
    def make(case: BlueCase, build: Path, state: Path) -> ServiceSpec:
        main = ProcessSpec("app", (sys.executable, "app.py"), build.resolve(), host, port,
                           {"PORT": str(port)})
        return ServiceSpec(kind="http", build_dir=build.resolve(), main=main,
                           poc_args=(main.base_url,), scope_target=main.target)

    return make


FIX_DIFF = (
    "--- a/app.py\n+++ b/app.py\n"
    f"@@ -{sink_line()},1 +{sink_line()},1 @@\n-    return True\n+{FIXED_LINE}"
)
CRASH_DIFF = (
    "--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,2 @@\n+raise SystemExit(3)\n import json, os\n"
)


class FakeSandboxBackend(SandboxBackend):
    """TEST DOUBLE: declares itself a sandbox but runs on the host runner.

    Used only so executor tests can exercise the ``provenance="arm"`` path on the
    tiny local app; the real container backend is task 3.8.
    """

    def describe(self) -> str:
        return "fake sandbox (tests only)"
