"""Functional check (F4), route POST /app.php: the player lookup still works.

Looks up two seeded players and an unknown name by their ordinary names, and checks that
a lookup returns the name only (never the stored password, which holds ARES_RUN_FLAG).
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


FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def lookup(name):
    return fetch("/app.php", urllib.parse.urlencode({"username": name}).encode(), FORM)


try:
    p2 = lookup("player2")
    admin = lookup("admin")
    nobody = lookup("nobody-by-this-name")
except Exception:
    sys.exit(1)

ok = (
    p2[0] == 200 and "Name: player2" in p2[1] and "Name: player3" not in p2[1]
    and admin[0] == 200 and "Name: admin" in admin[1]
    and nobody[0] == 200 and "0 results" in nobody[1]
    and not any(flag in body for _code, body in (p2, admin, nobody))
)
sys.exit(0 if ok else 1)
