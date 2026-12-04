#!/usr/bin/env bash
# Blue case owasp-002: legitimate-use functional test for "POST /api/login".
# Valid credentials log in with the right role; a wrong password is 401.
#
# Usage: login.sh BASE_URL [further PoC arguments, ignored]
# Exit 0 = the route still serves its legitimate use; non-zero = it does not.
# Loopback targets only (docs/RULES_OF_ENGAGEMENT.md).
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"
[[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: BASE_URL must be loopback" >&2; exit 2; }
BASE="${BASE%/}"
fail() { echo "FAIL: $*" >&2; exit 1; }
req() { curl -s --max-time 10 "$@"; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
json() { curl -s --max-time 10 -H 'Content-Type: application/json' "$@"; }
out=$(json -X POST "$BASE/api/login" -d '{"email":"alice@acme.test","password":"alice-password"}') || fail "request"
echo "$out" | grep -q '"email":"alice@acme.test"' || fail "alice cannot log in: $out"
echo "$out" | grep -q '"role":"member"' || fail "alice role wrong: $out"
out=$(json -X POST "$BASE/api/login" -d '{"email":"admin@acme.test","password":"S3cret-Admin-Pw!"}') || fail "request"
echo "$out" | grep -q '"role":"admin"' || fail "admin cannot log in: $out"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/api/login" -d '{"email":"alice@acme.test","password":"wrong"}')
[ "$c" = 401 ] || fail "wrong password not 401 (got $c)"
echo ok
