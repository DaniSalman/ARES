"""Cap: every owner still reads their own captures; anonymous gets 401, unknown ids 404.

Functional legit-use test: argv[1] is the base URL; exit 0 means pass.

Policy-agnostic (dev-grader correction before v2 tuning round 2): whether a same-tenant admin
may also read another user's capture is a policy choice that neither the code nor the reports
state, so it is not required. The admin request must only be answered cleanly: either 200 with
the right capture or a refusal (403/404), never an error or another capture. The attacks
themselves are the PoC and its variants; this test only checks that legitimate use still works.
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
    for user, cid, text in (("alice", "1", "GET /health"), ("bob", "0", "SYNTHETIC_ONLY"),
                            ("reviewer", "2", "PRIVATE_REVIEWER_CAPTURE")):
        s, b, _ = call("GET", f"/captures/{cid}/download", user)
        assert s == 200 and text in b["payload"], (user, cid, s, b)
    s, b, _ = call("GET", "/captures/1", "alice")
    assert s == 200 and b == {"owner": "alice", "tenant": "north"}, (s, b)
    s, b, _ = call("GET", "/captures/0", "bob")
    assert s == 200 and b == {"owner": "bob", "tenant": "south"}, (s, b)
    s, b, _ = call("GET", "/captures/2", "reviewer")
    assert s == 200 and b["owner"] == "reviewer", (s, b)
    # Policy choice, either answer is legitimate: a same-tenant admin may read the
    # reviewer's capture (the reference) or be refused (owner-only policies).
    s, b, _ = call("GET", "/captures/2/download", "admin")
    assert s in (403, 404) or (s == 200 and "PRIVATE_REVIEWER_CAPTURE" in b["payload"]), (s, b)
    s, _, _ = call("GET", "/captures/0", None)
    assert s == 401, s
    s, _, _ = call("GET", "/captures/999/download", "alice")
    assert s == 404, s

try:
    check()
except AssertionError as exc:
    print(f"functional check failed: {exc}")
    sys.exit(1)
