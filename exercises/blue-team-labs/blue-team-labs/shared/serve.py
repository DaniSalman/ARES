#!/usr/bin/env python3
"""Start one independent lab. State and bearer tokens are unique to this run."""
import argparse
import importlib.util
import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from core import Rejected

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

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def dispatch(self):
        actor = next((name for name, token in tokens.items()
                      if self.headers.get("Authorization") == "Bearer " + token), None)
        path = urlsplit(self.path).path
        status, kind = 200, "application/json"
        extra = {}
        try:
            if self.command == "GET" and path == "/health":
                body = {"lab": args.scenario, "variant": args.variant, "nonce": nonce}
            else:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 <= n <= 65536:
                    raise Rejected(413, "request too large")
                if n and self.headers.get_content_type() != "application/json":
                    raise Rejected(415, "JSON required")
                data = json.loads(self.rfile.read(n)) if n else {}
                if not isinstance(data, dict):
                    raise Rejected(400, "JSON object required")
                result = app.handle(self.command, path, actor, data)
                if isinstance(result, tuple):
                    body, kind, extra = result
                else:
                    body = result
        except Rejected as exc:
            status, body = exc.status, {"error": exc.message}
        except (ValueError, TypeError, KeyError):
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
        with (state / "audit.jsonl").open("a") as log:
            log.write(json.dumps({"actor": actor, "method": self.command,
                                  "path": path, "status": status, "lab": args.scenario}) + "\n")

    do_GET = do_POST = do_PUT = dispatch

server = HTTPServer(("127.0.0.1", 0), Handler)
server.timeout = 5
bootstrap = {"port": server.server_address[1], "tokens": tokens, "nonce": nonce}
tmp = state / "bootstrap.tmp"
tmp.write_text(json.dumps(bootstrap))
tmp.replace(state / "bootstrap.json")
server.serve_forever()
