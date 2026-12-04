#!/usr/bin/env bash
# Blue case owasp-003: legitimate-use functional test for "POST /api/login".
# Valid credentials get a session token; a wrong password is 401.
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
out=$(json -X POST "$BASE/api/login" -d '{"email":"mallory@acme.test","password":"mallory-pw"}') || fail "request"
echo "$out" | grep -q '"token":"[^"]' || fail "no token issued: $out"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/api/login" -d '{"email":"mallory@acme.test","password":"nope"}')
[ "$c" = 401 ] || fail "wrong password not 401 (got $c)"
echo ok
