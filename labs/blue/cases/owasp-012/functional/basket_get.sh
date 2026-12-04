#!/usr/bin/env bash
# Blue case owasp-012: legitimate-use functional test for "GET /rest/basket/:id".
# Users read their own basket; no token is 401.
#
# Usage: basket_get.sh BASE_URL [further PoC arguments, ignored]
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
out=$(req -H 'Authorization: Bearer tok_jim' "$BASE/rest/basket/2") || fail "request"
echo "$out" | grep -q 'Apple Juice (1000ml)' || fail "jim cannot read his basket: $out"
echo "$out" | grep -q '"status":"success"' || fail "status missing: $out"
out=$(req -H 'Authorization: Bearer tok_admin' "$BASE/rest/basket/1") || fail "request"
echo "$out" | grep -q 'Melon Bike' || fail "admin cannot read her basket: $out"
[ "$(code "$BASE/rest/basket/2")" = 401 ] || fail "no token not 401"
echo ok
