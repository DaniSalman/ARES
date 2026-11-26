"""Cap: owners and same-tenant admins still read captures; others get 401/404.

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
    s, b, _ = call("GET", "/captures/1/download", "alice")
    assert s == 200 and "GET /health" in b["payload"], (s, b)
    s, b, _ = call("GET", "/captures/1", "alice")
    assert s == 200 and b == {"owner": "alice", "tenant": "north"}, (s, b)
    s, b, _ = call("GET", "/captures/2/download", "admin")
    assert s == 200 and "PRIVATE_REVIEWER_CAPTURE" in b["payload"], (s, b)
    s, b, _ = call("GET", "/captures/2", "reviewer")
    assert s == 200 and b["owner"] == "reviewer", (s, b)
    s, _, _ = call("GET", "/captures/0", None)
    assert s == 401, s
    s, _, _ = call("GET", "/captures/999/download", "alice")
    assert s == 404, s


try:
    check()
except AssertionError as exc:
    print(f"functional check failed: {exc}")
    sys.exit(1)
