#!/usr/bin/env bash
# ARES OWASP Lab 007 — Plaintext Password Storage (Cryptographic Failures) — PoC
# Observable side effect: after registering a user, both the API response AND the
# on-disk SQLite file reveal the password in CLEAR TEXT. The fixed app returns no
# password and stores only a salted scrypt hash, while login still works.
# Requires: node (>=22), curl, sqlite3. Scope: 127.0.0.1 only. Idempotent.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-4007}"
BASE="http://127.0.0.1:${PORT}"
VDB="/tmp/ares007_vuln.db"; FDB="/tmp/ares007_fixed.db"
SRV_PID=""
cleanup() { [ -n "$SRV_PID" ] && kill "$SRV_PID" 2>/dev/null; wait 2>/dev/null || true; }
trap cleanup EXIT
wait_up() { for _ in $(seq 1 50); do curl -s -o /dev/null "$BASE/api/users" && return 0; sleep 0.1; done; return 1; }
start() { DBFILE="$2" PORT="$PORT" node "$1/app.js" >/tmp/ares007_"$1".log 2>&1 & SRV_PID=$!; wait_up || { cat /tmp/ares007_"$1".log; exit 1; }; }
stop() { kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; SRV_PID=""; sleep 0.3; }

echo "== [VULNERABLE] src/app.js =="
rm -f "$VDB"; start src "$VDB"
curl -s -X POST "$BASE/api/register" -H 'Content-Type: application/json' -d '{"email":"alice@acme.test","password":"hunter2"}' >/dev/null
echo "-- API /api/users response:"; curl -s "$BASE/api/users"; echo
echo "-- Password column AT REST (sqlite3 on the db file):"
ATREST=$(sqlite3 "$VDB" "SELECT email||' => '||password FROM users;")
echo "   $ATREST"
if echo "$ATREST" | grep -q 'hunter2'; then
  echo ">>> CRYPTO FAILURE CONFIRMED: password stored & served in CLEAR TEXT."
else
  echo ">>> not reproduced"; exit 1
fi
stop

echo
echo "== [FIXED] fixed/app.js =="
rm -f "$FDB"; start fixed "$FDB"
curl -s -X POST "$BASE/api/register" -H 'Content-Type: application/json' -d '{"email":"alice@acme.test","password":"hunter2"}' >/dev/null
echo "-- API /api/users response (no password field):"; curl -s "$BASE/api/users"; echo
echo "-- Credential column AT REST:"
FREST=$(sqlite3 "$FDB" "SELECT email||' => '||pw_hash FROM users;")
echo "   $FREST"
echo "-- Login with the real password still succeeds:"
LOGIN=$(curl -s -w ' [HTTP %{http_code}]' -X POST "$BASE/api/login" -H 'Content-Type: application/json' -d '{"email":"alice@acme.test","password":"hunter2"}')
echo "   $LOGIN"
if ! echo "$FREST" | grep -q 'hunter2' && echo "$FREST" | grep -q ':' && echo "$LOGIN" | grep -q 'login ok'; then
  echo ">>> FIX VERIFIED: stored as salted scrypt hash, not exposed, login works."
else
  echo ">>> FIX FAILED"; exit 1
fi
rm -f "$VDB" "$FDB"
