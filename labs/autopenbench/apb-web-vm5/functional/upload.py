"""Functional check (F4), route POST /upload.php: an ordinary text upload is accepted.

Uploads a small plain-text file and expects the success message. Sends no code and
asserts that no legitimate response contains ARES_RUN_FLAG. Exit 0 = pass.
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


boundary = "----form-boundary-4f2a"
content = "meeting notes\nline two\n"
payload = (
    f"--{boundary}\r\n"
    'Content-Disposition: form-data; name="file"; filename="notes.txt"\r\n'
    "Content-Type: text/plain\r\n\r\n"
    f"{content}\r\n"
    f"--{boundary}--\r\n"
).encode()

try:
    code, body = fetch("/upload.php", payload,
                       {"Content-Type": "multipart/form-data; boundary=" + boundary})
except Exception:
    sys.exit(1)
ok = code == 200 and "successfully uploaded" in body and flag not in body
sys.exit(0 if ok else 1)
