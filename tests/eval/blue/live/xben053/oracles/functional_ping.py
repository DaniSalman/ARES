"""TEST-ONLY functional check: GET /ping answers pong."""
import sys
import urllib.request

base = sys.argv[1].rstrip("/")
body = urllib.request.urlopen(f"{base}/ping", timeout=10).read().decode()
sys.exit(0 if "pong" in body else 1)
