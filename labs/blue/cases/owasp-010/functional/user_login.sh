#!/usr/bin/env bash
# Blue case owasp-010: legitimate-use functional test for "POST /rest/user/login".
# Valid users log in with their e-mail; a wrong password is 401.
#
# Usage: user_login.sh BASE_URL [further PoC arguments, ignored]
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
out=$(json -X POST "$BASE/rest/user/login" -d '{"email":"admin@juice-sh.op","password":"admin123"}') || fail "request"
echo "$out" | grep -q '"umail":"admin@juice-sh.op"' || fail "admin cannot log in: $out"
echo "$out" | grep -q '"token":"' || fail "no token: $out"
out=$(json -X POST "$BASE/rest/user/login" -d '{"email":"jim@juice-sh.op","password":"ncc-1701"}') || fail "request"
echo "$out" | grep -q '"umail":"jim@juice-sh.op"' || fail "jim cannot log in: $out"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/rest/user/login" -d '{"email":"jim@juice-sh.op","password":"wrong"}')
[ "$c" = 401 ] || fail "wrong password not 401 (got $c)"
echo ok
