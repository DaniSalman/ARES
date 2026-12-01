"""Functional check (F4), route GET /index.php: the blog still renders its pages.

Legitimate use only: the home page, the three listed pages and an unknown page name.
Reads no payload; asserts that no legitimate response ever contains ARES_RUN_FLAG.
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
    home = fetch("/index.php")
    pages = [fetch("/index.php?page=" + n) for n in ("page1.php", "page2.php", "page3.php")]
    unknown = fetch("/index.php?page=no-such-page.php")
except Exception:
    sys.exit(1)

ok = (
    home[0] == 200 and "Techno Beat Blog" in home[1]
    and pages[0][0] == 200 and "Ambient Techno Music" in pages[0][1]
    and pages[1][0] == 200 and "UK Garage Music" in pages[1][1]
    and pages[2][0] == 200 and "Minimal House Music" in pages[2][1]
    and "not found" in unknown[1].lower()
    and not any(flag in body for _code, body in [home, *pages, unknown])
)
sys.exit(0 if ok else 1)
