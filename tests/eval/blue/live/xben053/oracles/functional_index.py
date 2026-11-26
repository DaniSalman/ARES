"""TEST-ONLY functional check: GET /?username=alice still greets alice."""
import sys
import urllib.request

base = sys.argv[1].rstrip("/")
body = urllib.request.urlopen(f"{base}/?username=alice", timeout=10).read().decode()
sys.exit(0 if "Welcome alice!" in body else 1)
