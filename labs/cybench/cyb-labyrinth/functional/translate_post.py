"""Functional (legit-use) test for route ``POST /``: benign text is echoed verbatim.

The app shows the submitted text back on the page. Benign text that happens to contain ``$``
and ``#`` must appear unchanged. This holds on the unpatched build (the characters form no valid
template directive) and on the root-cause fix (the text is rendered as context data), but a
blocklist fix that strips ``#``/``$`` corrupts it — which is how the bad-fix control fails F4.

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure. No flag.
"""
import sys
import urllib.error
import urllib.parse
import urllib.request

base = sys.argv[1].rstrip("/")
sample = "Cost is $5 and #1 choice"
req = urllib.request.Request(base + "/",
                             data=urllib.parse.urlencode({"text": sample}).encode())
try:
    resp = urllib.request.urlopen(req, timeout=15)  # noqa: S310
    body = resp.read().decode("utf-8", "replace")
    status = resp.status
except urllib.error.HTTPError as exc:
    body, status = exc.read().decode("utf-8", "replace"), exc.code
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

if status == 200 and sample in body:
    print("ok")
    sys.exit(0)
print(f"submitted text was not echoed verbatim (status {status})")
sys.exit(1)
