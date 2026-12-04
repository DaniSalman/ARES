"""Loopback HTTP launcher for an HTB-reconstruction case build (oracle asset).

Team-authored, adapted from the exercise's ``shared/serve.py``. It is never part
of a Blue workspace: the case recipe mounts it read-only in the oracle container
and starts ``python3 -I labs/htb/serve.py <build> <port> <state>``.

It imports ``<build>/app.py`` (with ``<build>`` on ``sys.path`` for ``core``),
builds ``Lab(<state>)``, and serves it on 127.0.0.1 only. Identity comes from a
bearer token mapped to a server-owned fixture user; the tokens are fixed
(``tok_<user>``) because they are lab fixtures, not secrets, and the PoCs, tests
and replay set need them. The upstream request budget is dropped (the health
window replays traffic every second); JSON framing checks are kept.
"""

import importlib.util
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

build, port, state = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3])
state.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(build))
spec = importlib.util.spec_from_file_location("app", build / "app.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
core = sys.modules["core"]
app = module.Lab(state)
TOKENS = {"tok_" + name: name for name in app.users}


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate JSON key")
        out[key] = value
    return out


def reject_constant(_value):
    raise ValueError("invalid JSON constant")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *_):
        pass

    def dispatch(self):
        auth = self.headers.get("Authorization", "")
        actor = TOKENS.get(auth.removeprefix("Bearer ")) if auth.startswith("Bearer ") else None
        status, kind, extra = 200, "application/json", {}
        try:
            if len(self.path) > 2048 or not self.path.startswith("/") or \
                    self.path.startswith("//"):
                raise core.Rejected(400, "origin-form request target required")
            path = urlsplit(self.path).path
            if self.command == "GET" and path == "/health":
                body = {"ok": True}
            else:
                lengths = self.headers.get_all("Content-Length", [])
                if self.headers.get("Transfer-Encoding") is not None or len(lengths) > 1:
                    raise core.Rejected(400, "ambiguous request framing")
                n = int(lengths[0]) if lengths else 0
                if not 0 <= n <= 65536:
                    raise core.Rejected(413, "request too large")
                if n and self.headers.get_content_type() != "application/json":
                    raise core.Rejected(415, "JSON required")
                raw = self.rfile.read(n)
                data = json.loads(raw, object_pairs_hook=unique_object,
                                  parse_constant=reject_constant) if n else {}
                if not isinstance(data, dict):
                    raise core.Rejected(400, "JSON object required")
                result = app.handle(self.command, path, actor, data)
                body, kind, extra = result if isinstance(result, tuple) else (result, kind, {})
        except core.Rejected as exc:
            status, body = exc.status, {"error": exc.message}
        except (ValueError, TypeError, KeyError, RecursionError):
            status, body = 400, {"error": "bad request"}
        except Exception as exc:  # noqa: BLE001 - a lab error is a 500, never a crash
            status, body = 500, {"error": "lab error", "type": type(exc).__name__}
        out = (json.dumps(body) if kind == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(out)))
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PUT = do_DELETE = dispatch


HTTPServer(("127.0.0.1", port), Handler).serve_forever()
