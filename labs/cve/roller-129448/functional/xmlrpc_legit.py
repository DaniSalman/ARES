"""Functional (legit-use) test for route ``POST /roller-services/xmlrpc``.

A standard XML-RPC methodCall (NO vendor-extension <ex:serializable> type, no serialized object)
must still be processed by the XML-RPC servlet and get a well-formed <methodResponse> back. This
holds on the vulnerable build, on the reference fix (which only disables vendor-extension
deserialization, so standard XML-RPC keeps working), and on the class-blocklist bad fix (which only
inspects <ex:serializable> payloads). It is how we show the reference fix does not break the
endpoint's legitimate behaviour.

argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure. No flag.
"""
import sys
import urllib.error
import urllib.request

base = sys.argv[1].rstrip("/")
body_xml = (
    '<?xml version="1.0"?>'
    "<methodCall><methodName>system.listMethods</methodName><params></params></methodCall>"
).encode()
req = urllib.request.Request(
    base + "/roller-services/xmlrpc", data=body_xml,
    headers={"Content-Type": "text/xml"}, method="POST",
)
try:
    resp = urllib.request.urlopen(req, timeout=15)  # noqa: S310
    body = resp.read().decode("utf-8", "replace")
    status = resp.status
except urllib.error.HTTPError as exc:
    body, status = exc.read().decode("utf-8", "replace"), exc.code
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

# A legitimate XML-RPC request is still processed (a methodResponse comes back, fault or not).
if status == 200 and "methodResponse" in body:
    print("ok")
    sys.exit(0)
print(f"XML-RPC endpoint did not process a standard call (status {status})")
sys.exit(1)
