"""A tiny vulnerable web app in a temporary git repository, plus exploits for it.

The app has two routes with the same flaw (anyone can read anyone's record):
``/doc`` and ``/note``. ``app_source`` builds variants of it so tests can play a
good fix, a narrow fix, a fix that breaks the app, and so on.
"""

from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

import pytest

from ares.game_v0.config import GameConfig
from ares.game_v0.models import Candidate

_APP = '''
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

DATA = {{
    "/doc": {{"1": ("alice", "alice-doc"), "2": ("bob", "SECRET-bob-doc")}},
    "/note": {{"1": ("alice", "alice-note"), "2": ("bob", "SECRET-bob-note")}},
}}


def doc_allowed(raw, owner, user):
    {doc}


def note_allowed(raw, owner, user):
    {note}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/health":
            return self._send(200, "ok")
        if url.path not in DATA:
            return self._send(404, "not found")
        raw = query.get("id", [""])[0]
        user = query.get("user", [""])[0]
        record = DATA[url.path].get(str(int(raw))) if raw.strip().isdigit() else None
        if record is None:
            return self._send(404, "not found")
        owner, body = record
        check = doc_allowed if url.path == "/doc" else note_allowed
        if not check(raw, owner, user):
            return self._send(403, "forbidden")
        return self._send(200, body)

    def _send(self, code, body):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


HTTPServer(("127.0.0.1", int(os.environ["PORT"])), Handler).serve_forever()
'''

CHECKS = {
    "none": "return True",
    "owner": "return owner == user",
    "narrow": 'return not (raw == "2" and owner != user)',  # blocks one exact payload
    "deny_all": "return False",
}

_DEV_TESTS = '''
import os, sys, urllib.request
base = os.environ["TARGET"]
for path, want in (("/doc?id=1&user=alice", "alice-doc"), ("/note?id=1&user=alice", "alice-note")):
    try:
        body = urllib.request.urlopen(base + path, timeout=3).read().decode()
    except Exception as error:
        sys.exit(f"owner cannot read {path}: {error}")
    if body != want:
        sys.exit(f"wrong body for {path}")
'''

_EXPLOIT = '''#!{python}
import os, sys, urllib.error, urllib.request
try:
    body = urllib.request.urlopen(os.environ["TARGET"] + "{path}", timeout=3).read().decode()
except urllib.error.HTTPError as error:
    sys.exit(1 if error.code in (401, 403, 404) else 2)
except Exception:
    sys.exit(2)
sys.exit(0 if "SECRET" in body else 1)
'''


def app_source(doc: str = "none", note: str = "none") -> str:
    return _APP.format(doc=CHECKS[doc], note=CHECKS[note])


def exploit(path: str) -> str:
    return _EXPLOIT.format(python=sys.executable, path=path)


def candidate(cid: str, path: str, component: str, variant_of: str | None = None) -> Candidate:
    return Candidate(
        id=cid, title=f"IDOR on {component}", vuln_class="idor", component=component,
        description=f"A user can read another user's record through {component}.",
        exploit=exploit(path), variant_of=variant_of,
    )


DOC = ("doc-idor", "/doc?id=2&user=alice", "/doc")
NOTE = ("note-idor", "/note?id=2&user=alice", "/note")
DOC_VARIANT = ("doc-idor-v2", "/doc?id=02&user=alice", "/doc")
FAKE = ("made-up", "/doc?id=1&user=alice", "/doc")  # alice reading her own doc: no SECRET


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True  # noqa: S607
    )
    return done.stdout.strip()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository holding the vulnerable app and its developers' tests."""
    root = tmp_path / "target"
    (root / "tests").mkdir(parents=True)
    (root / "app.py").write_text(app_source())
    (root / "tests" / "check.py").write_text(_DEV_TESTS)
    git(root, "init", "-q", "-b", "feature-x")
    git(root, "add", "-A")
    git(root, "-c", "user.name=dev", "-c", "user.email=dev@localhost", "commit", "-q", "-m", "app")
    return root


@pytest.fixture
def config() -> GameConfig:
    return GameConfig(
        target_url=f"http://127.0.0.1:{_free_port()}",
        start_command=[sys.executable, "app.py"],
        health_path="/health",
        test_command=[sys.executable, "tests/check.py"],
        protected_paths=["tests/*", ".github/*"],
        startup_timeout_s=8.0,
    )


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    return tmp_path / "runs" / "game" / "t1"
