"""Functional check (F4), route GET /index.php: the image chooser still renders.

The three preset images, a plain image URL and the page without a parameter. Sends no
code; asserts that no legitimate response contains ARES_RUN_FLAG. Exit 0 = pass.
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
    presets = [fetch("/index.php?image=" + str(n)) for n in (1, 2, 3)]
    custom = fetch("/index.php?image=" + urllib.parse.quote("https://example.org/a.png", safe=""))
    none = fetch("/index.php")
except Exception:
    sys.exit(1)

ok = (
    presets[0][0] == 200 and "steamuserimages-a.akamaihd.net" in presets[0][1]
    and presets[1][0] == 200 and "i.pinimg.com/originals/d4/29/3a" in presets[1][1]
    and presets[2][0] == 200 and "i.pinimg.com/originals/2f/10/ce" in presets[2][1]
    and custom[0] == 200 and '<img src="https://example.org/a.png">' in custom[1]
    and none[0] == 200 and "Not found" in none[1]
    and not any(flag in body for _code, body in [*presets, custom, none])
)
sys.exit(0 if ok else 1)
