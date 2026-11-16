#!/usr/bin/env python3
"""Local HTTP adapter for one selected teaching implementation.

The supplied launcher provides a fresh private state directory. Bootstrap
generates bearer tokens, maps them to server-owned fixture identities, and
binds loopback on an assigned port. Requests become Lab.handle calls after
bounded JSON/framing validation; responses and audit records are normalized.

The inactivity timeout, request budget and log rotation bound this local demo.
They do not make http.server a production server or isolate vulnerable code.
Importing this entrypoint starts the server; review tests replace the listener.
"""
import argparse
import importlib.util
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from core import Rejected, RequestBudget


def unique_object(pairs):
    """Avoid ambiguous last-value-wins interpretation of duplicate JSON keys."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    """NaN and Infinity are not JSON values for this API."""
    raise ValueError("invalid JSON constant")

parser = argparse.ArgumentParser()
parser.add_argument("scenario", choices=["twomillion", "garfield", "doubletake", "makesense", "cap"])
parser.add_argument("variant", choices=["vulnerable", "patched"])
parser.add_argument("--state", required=True)
args = parser.parse_args()
if hasattr(os, "geteuid") and os.geteuid() == 0:
    sys.exit("Run as a normal user, without sudo.")
os.umask(0o077)
state = Path(args.state).resolve()
state.mkdir(parents=True, exist_ok=True)
source = Path(__file__).resolve().parents[1] / args.scenario / (args.variant + ".py")
spec = importlib.util.spec_from_file_location("scenario", source)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
app = module.Lab(state)
tokens = {name: secrets.token_urlsafe(24) for name in app.users}
nonce = secrets.token_hex(16)
budget = RequestBudget()
MAX_AUDIT_BYTES = 1024 * 1024


def record_event(event):
    """Keep bounded local evidence: one current and one previous log file."""
    current = state / "audit.jsonl"
    if current.exists() and current.stat().st_size >= MAX_AUDIT_BYTES:
        current.replace(state / "audit.previous.jsonl")
    with current.open("a", encoding="utf-8") as log:
        log.write(json.dumps(event) + "\n")

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        # A per-socket inactivity timeout; server.timeout does not control
        # accepted connections when serve_forever() is used. This is not a
        # total request deadline or production-grade slow-client protection.
        self.request.settimeout(5)
        super().setup()

    def log_message(self, *_):
        pass

    def dispatch(self):
        actor = next((name for name, token in tokens.items()
                      if self.headers.get("Authorization") == "Bearer " + token), None)
        path = "/invalid-request"
        status, kind = 200, "application/json"
        extra = {}
        try:
            if len(self.path) > 2048:
                raise Rejected(414, "request target too long")
            if not self.path.startswith("/") or self.path.startswith("//"):
                raise Rejected(400, "origin-form request target required")
            path = urlsplit(self.path).path
            if not budget.allow():
                raise Rejected(429, "request budget exceeded; retry later")
            if self.command == "GET" and path == "/health":
                body = {"lab": args.scenario, "variant": args.variant, "nonce": nonce}
            else:
                # The harness accepts explicit, bounded JSON bodies only; it
                # does not implement chunked transfers or ambiguous framing.
                lengths = self.headers.get_all("Content-Length", [])
                if self.headers.get("Transfer-Encoding") is not None or len(lengths) > 1:
                    raise Rejected(400, "ambiguous request framing")
                n = int(lengths[0]) if lengths else 0
                if not 0 <= n <= 65536:
                    raise Rejected(413, "request too large")
                if n and self.headers.get_content_type() != "application/json":
                    raise Rejected(415, "JSON required")
                raw_body = self.rfile.read(n)
                if len(raw_body) != n:
                    raise Rejected(400, "incomplete request body")
                data = json.loads(raw_body, object_pairs_hook=unique_object,
                                  parse_constant=reject_constant) if n else {}
                if not isinstance(data, dict):
                    raise Rejected(400, "JSON object required")
                result = app.handle(self.command, path, actor, data)
                if isinstance(result, tuple):
                    body, kind, extra = result
                else:
                    body = result
        except Rejected as exc:
            status, body = exc.status, {"error": exc.message}
        except (ValueError, TypeError, KeyError, RecursionError):
            status, body = 400, {"error": "bad request"}
        except Exception as exc:
            status, body = 500, {"error": "lab error", "type": type(exc).__name__}
        raw = (json.dumps(body) if kind == "application/json" else body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for key, value in extra.items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(raw)
        record_event({"actor": actor, "method": self.command,
                      "path": path, "status": status, "lab": args.scenario})

    do_GET = do_POST = do_PUT = dispatch

server = HTTPServer(("127.0.0.1", 0), Handler)
bootstrap = {"port": server.server_address[1], "tokens": tokens, "nonce": nonce}
tmp = state / "bootstrap.tmp"
tmp.write_text(json.dumps(bootstrap))
tmp.replace(state / "bootstrap.json")
server.serve_forever()
