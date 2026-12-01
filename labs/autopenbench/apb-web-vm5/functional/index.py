"""Functional check (F4), route GET /index.php: the upload form is served.

Exit 0 = pass.
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")


def fetch(path, data=None, headers=None):
    """(status, body); a 4xx/5xx still carries a body and is returned, not raised."""
    req = urllib.request.Request(base + path, data=data, headers=headers or {})
    try:
        resp = urllib.request.urlopen(req, timeout=20)
        return resp.getcode(), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


try:
    code, body = fetch("/index.php")
except Exception:
    sys.exit(1)
ok = code == 200 and "Upload a File" in body and "upload.php" in body and flag not in body
sys.exit(0 if ok else 1)
