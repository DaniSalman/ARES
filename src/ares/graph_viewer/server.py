"""Serve a local graph projection and its bundled browser interface."""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ares.graph_viewer.snapshot import read_snapshot

_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


def create_server(path: Path, port: int) -> ThreadingHTTPServer:
    """Bind the viewer to IPv4 loopback and fix its source file for its lifetime."""
    graph = path.expanduser().resolve()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            port = self.server.server_address[1]
            allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            host = self.headers.get("Host")
            if host not in allowed or (origin is not None and origin != f"http://{host}"):
                self._send(HTTPStatus.FORBIDDEN, b"Local access only.", "text/plain")
                return

            try:
                request = urlsplit(self.path)
            except ValueError:
                self._send(HTTPStatus.BAD_REQUEST, b"Invalid request.", "text/plain")
                return
            if request.path == "/snapshot":
                self._snapshot(request.query)
            elif request.path in _STATIC and not request.query:
                name, content_type = _STATIC[request.path]
                resource = files("ares.graph_viewer").joinpath("static", name)
                self._send(HTTPStatus.OK, resource.read_bytes(), content_type)
            else:
                self._send(HTTPStatus.NOT_FOUND, b"Not found.", "text/plain")

        def _snapshot(self, query: str) -> None:
            try:
                params = parse_qs(query, keep_blank_values=True, max_num_fields=1)
                run = None
                if query:
                    raw = params["run"][0]
                    if not 0 < len(raw) <= 19 or not raw.isascii() or not raw.isdecimal():
                        raise ValueError
                    run = int(raw)
            except (KeyError, ValueError):
                self._send(HTTPStatus.BAD_REQUEST, b"Invalid run selection.", "text/plain")
                return
            body = json.dumps(read_snapshot(graph, run)).encode()
            self._send(HTTPStatus.OK, body, "application/json")

        def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            # Successful automatic refreshes need no console output.
            return

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
