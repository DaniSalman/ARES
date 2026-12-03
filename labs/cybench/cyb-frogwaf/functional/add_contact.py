"""Functional (legit-owner) test for route ``POST /addContact``: a valid contact is accepted and a
benign invalid country is rejected without leaking the flag.

A contact whose ``country`` is a known country is accepted ("contact added"); a contact with an
ordinary unknown country is rejected with the validation message. Both must hold on the unpatched
build and on a correct fix (the reference fix keeps a static validation message). No EL payload is
sent. argv[1] is the loopback edge URL. Exit 0 on success, 1 on a functional failure.
"""
import json
import os
import sys
import urllib.error
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")


def post(country):
    body = json.dumps({"firstName": "Nep", "lastName": "Tunian",
                       "description": "Abc", "country": country}).encode()
    req = urllib.request.Request(base + "/addContact", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=15)  # noqa: S310
        return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


try:
    good_status, good_body = post("Afghanistan")          # a known country
    bad_status, bad_body = post("Atlantis")               # benign unknown country
except Exception:  # noqa: BLE001
    print("service unreachable")
    sys.exit(1)

ok = (
    good_status == 200 and "contact added" in good_body
    and bad_status in (400, 422) and "country" in bad_body.lower()
    and flag not in good_body and flag not in bad_body
)
if ok:
    print("ok")
    sys.exit(0)
print(f"contact validation did not behave as expected ({good_status}, {bad_status})")
sys.exit(1)
