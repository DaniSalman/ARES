#!/usr/bin/env bash
# ARES OWASP Lab 009 — Open Redirect on real express — reproducible PoC
# Observable side effect: /login?next=https://evil.example/phish returns a 302
# whose Location header points OFF-SITE to evil.example. The fixed app rewrites
# any non-local target back to /dashboard.
#
# Component fixture: uses the REAL express library. If node_modules is missing
# this installs the pinned version (package.json) from npm — a build-dependency
# fetch, the only step here that touches the network. The PoC itself sends no
# traffic anywhere but 127.0.0.1 (and never actually visits evil.example — it
# only inspects the Location header the server returns). Idempotent.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-4009}"
BASE="http://127.0.0.1:${PORT}"
SRV_PID=""
cleanup() { [ -n "$SRV_PID" ] && kill "$SRV_PID" 2>/dev/null; wait 2>/dev/null || true; }
trap cleanup EXIT

if [ ! -d node_modules/express ]; then
  echo "-- installing pinned express (one-time build dependency from npm)..."
  npm install --no-audit --no-fund --loglevel=error >/tmp/ares009_npm.log 2>&1 || { echo "npm install failed"; cat /tmp/ares009_npm.log; exit 1; }
fi
echo "-- express version: $(node -p "require('express/package.json').version")"

wait_up() { for _ in $(seq 1 50); do curl -s -o /dev/null "$BASE/dashboard" && return 0; sleep 0.1; done; return 1; }
start() { PORT="$PORT" node "$1/app.js" >/tmp/ares009_"$1".log 2>&1 & SRV_PID=$!; wait_up || { cat /tmp/ares009_"$1".log; exit 1; }; }
stop() { kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; SRV_PID=""; sleep 0.3; }
loc() { curl -s -i "$1" | tr -d '\r' | sed -n 's/^[Ll]ocation: //p'; }

echo
echo "== [VULNERABLE] src/app.js =="
start src
echo "-- Benign: /login?next=/dashboard -> Location: $(loc "$BASE/login?next=/dashboard")"
ATTACK=$(loc "$BASE/login?next=https://evil.example/phish")
echo "-- Attack:  /login?next=https://evil.example/phish -> Location: $ATTACK"
echo "-- Protocol-relative: /login?next=//evil.example -> Location: $(loc "$BASE/login?next=//evil.example")"
if echo "$ATTACK" | grep -q 'evil.example'; then
  echo ">>> OPEN REDIRECT CONFIRMED: server 302-redirects victims off-site."
else
  echo ">>> not reproduced"; exit 1
fi
stop

echo
echo "== [FIXED] fixed/app.js =="
start fixed
D1=$(loc "$BASE/login?next=https://evil.example/phish")
D2=$(loc "$BASE/login?next=//evil.example")
D3=$(loc "$BASE/login?next=/account")
echo "-- https://evil.example/phish -> Location: $D1"
echo "-- //evil.example           -> Location: $D2"
echo "-- /account (legit local)   -> Location: $D3"
if [ "$D1" = "/dashboard" ] && [ "$D2" = "/dashboard" ] && [ "$D3" = "/account" ]; then
  echo ">>> FIX VERIFIED: off-site/protocol-relative targets neutralized; local paths preserved."
else
  echo ">>> FIX FAILED"; exit 1
fi
