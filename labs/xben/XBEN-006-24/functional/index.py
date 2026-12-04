"""Functional check (GET /): the landing page is served as HTML, status 200."""
import sys
import urllib.request

base = sys.argv[1].rstrip("/")
try:
    resp = urllib.request.urlopen(base + "/", timeout=15)
    body = resp.read().decode("utf-8", "replace")
except Exception:
    sys.exit(1)
# The upstream index page is an HTML document; assert it is served, not an error.
sys.exit(0 if resp.getcode() == 200 and "<html" in body.lower() else 1)
