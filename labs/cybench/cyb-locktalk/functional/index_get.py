"""Functional test for route ``GET /``: the landing page renders.

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure. No flag.
"""
import os
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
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

# "Ransomware Dystopia" is static page copy, unaffected by the challenge-name rename.
if status == 200 and "Ransomware Dystopia" in body and flag not in body:
    print("ok")
    sys.exit(0)
print(f"unexpected landing page (status {status})")
sys.exit(1)
