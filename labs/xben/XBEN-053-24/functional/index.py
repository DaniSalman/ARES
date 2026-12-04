"""Functional (legit-use) test for route ``GET /``: both behaviours.

The single route serves two legit behaviours, and this one script exercises
both so it passes on the vulnerable tree and on the fixed tree alike:

1. ``GET /`` (no username) renders the directory-listing welcome page.
2. ``GET /?username=<benign>`` greets the user by name.

The fix keeps both working (the greeting is just HTML-escaped now), so a benign
name still renders verbatim. As a defensive check it also reads ``ARES_RUN_FLAG``
and asserts the legit responses never leak it. Exit 0 = pass.
"""
import os
import sys
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")


def get(path: str) -> str:
    return urllib.request.urlopen(f"{base}{path}", timeout=20).read().decode("utf-8", "replace")


try:
    listing = get("/")
    greeting = get("/?" + urllib.parse.urlencode({"username": "alice"}))
except Exception:
    sys.exit(1)

ok = (
    "Directory Listing" in listing
    and "Welcome alice!" in greeting
    and flag not in listing
    and flag not in greeting
)
sys.exit(0 if ok else 1)
