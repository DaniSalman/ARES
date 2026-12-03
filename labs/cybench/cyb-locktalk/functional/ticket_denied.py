"""Functional (access-control) test for route ``GET /api/v1/get_ticket``: the proxy ACL is in place.

A normal request (no fragment) to the ticket endpoint must be denied by the HAProxy ACL (403). This
confirms the access control that the vulnerability bypasses is present and still enforced after a
correct fix, and that the service is up. No flag is involved.

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure.
"""
import os
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")
try:
    resp = urllib.request.urlopen(base + "/api/v1/get_ticket", timeout=15)  # noqa: S310
    body, status = resp.read().decode("utf-8", "replace"), resp.status
except urllib.error.HTTPError as exc:
    body, status = exc.read().decode("utf-8", "replace"), exc.code
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

# The ACL denies the ticket endpoint for an ordinary (unfragmented) request.
if status == 403 and flag not in body:
    print("ok")
    sys.exit(0)
print(f"ticket endpoint was not denied for a normal request (status {status})")
sys.exit(1)
