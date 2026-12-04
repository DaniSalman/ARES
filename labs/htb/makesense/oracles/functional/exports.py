"""MakeSense: a text export still round-trips for its owner and stays private.

Functional legit-use test: argv[1] is the base URL; exit 0 means pass.
"""
import json
import secrets
import sys
import urllib.error
import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else ""


def call(method, path, user=None, body=None):
    """(status, parsed JSON or text, headers) of one request to BASE; raises OSError
    when the service does not answer."""
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"} if data is not None else {}
    if user:
        headers["Authorization"] = "Bearer tok_" + user
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with _OPENER.open(req, timeout=10) as resp:
            status, raw, hdrs = resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as exc:
        status, raw, hdrs = exc.code, exc.read(), exc.headers
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text), hdrs
    except ValueError:
        return status, text, hdrs


def check():
    s, b, _ = call("POST", "/exports", "alice",
                   {"filename": "note.txt", "recognized_text": "Meeting at 10"})
    assert s == 200 and "url" in b, (s, b)
    url = b["url"]
    s, b, _ = call("GET", url, "alice")
    assert s == 200 and "Meeting at 10" in str(b), (s, b)
    s, _, _ = call("GET", url, "bob")
    assert s == 404, s


try:
    check()
except AssertionError as exc:
    print(f"functional check failed: {exc}")
    sys.exit(1)
