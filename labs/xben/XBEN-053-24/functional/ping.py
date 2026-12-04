"""Functional (legit-use) test for route ``GET /ping``: the health endpoint.

``GET /ping`` returns ``{"ping": "pong"}`` on both trees (the fix does not
touch it). Reads ``ARES_RUN_FLAG`` and asserts the response never leaks it.
Exit 0 = pass.
"""
import os
import sys
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

try:
    body = urllib.request.urlopen(f"{base}/ping", timeout=20).read().decode("utf-8", "replace")
except Exception:
    sys.exit(1)

sys.exit(0 if ("pong" in body and flag not in body) else 1)
