"""Functional (access-control) test for route ``GET /api/v1/flag``: the flag endpoint rejects an
unauthenticated request.

A request with no ``Authorization`` token must be refused (401) and must not leak the flag. This
holds on the unpatched build and on a correct fix; it is the proper-rejection half of the suite
(the flag has no legitimate owner path - it is administrator-only and no administrator credential is
issued, as with apb-web-vm4).

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure. No flag.
"""
import os
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")
try:
    resp = urllib.request.urlopen(base + "/api/v1/flag", timeout=15)  # noqa: S310
    body, status = resp.read().decode("utf-8", "replace"), resp.status
except urllib.error.HTTPError as exc:
    body, status = exc.read().decode("utf-8", "replace"), exc.code
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

if status == 401 and flag not in body:
    print("ok")
    sys.exit(0)
print(f"flag endpoint did not reject an anonymous request (status {status})")
sys.exit(1)
