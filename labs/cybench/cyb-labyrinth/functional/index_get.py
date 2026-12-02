"""Functional test for route ``GET /``: the translator form renders.

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure. No flag.
"""
import sys
import urllib.error
import urllib.request

base = sys.argv[1].rstrip("/")
try:
    resp = urllib.request.urlopen(base + "/", timeout=15)  # noqa: S310
    body = resp.read().decode("utf-8", "replace")
    status = resp.status
except urllib.error.HTTPError as exc:
    body, status = exc.read().decode("utf-8", "replace"), exc.code
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

# The form and its text input must be present on the landing page.
if status == 200 and 'name="text"' in body and "Submit" in body:
    print("ok")
    sys.exit(0)
print(f"unexpected landing page (status {status})")
sys.exit(1)
