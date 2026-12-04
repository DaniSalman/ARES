"""Functional check (GET /ping): the health endpoint answers pong."""
import sys
import urllib.request

base = sys.argv[1].rstrip("/")
try:
    body = urllib.request.urlopen(base + "/ping", timeout=15).read().decode("utf-8", "replace")
except Exception:
    sys.exit(1)
sys.exit(0 if "pong" in body else 1)
