"""Functional (legit-use) test for route ``GET /``: the converter landing page.

``GET /`` serves the Markdown-converter HTML form on both trees (the fix does not touch it).
Asserts a 200 HTML document is served, and that it never leaks ``ARES_RUN_FLAG``. Exit 0 = pass.
"""
import os
import sys
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

try:
    resp = urllib.request.urlopen(base + "/", timeout=20)
    body = resp.read().decode("utf-8", "replace")
except Exception:
    sys.exit(1)

ok = (
    resp.getcode() == 200
    and "<html" in body.lower()
    and "Converter" in body
    and flag not in body
)
sys.exit(0 if ok else 1)
