#!/usr/bin/env bash
# Blue case owasp-004: legitimate-use functional test for "GET /api/expenses/:id".
# An expense can be read; an unknown id is 404.
#
# Usage: expense_get.sh BASE_URL [further PoC arguments, ignored]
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
out=$(req "$BASE/api/expenses/1") || fail "request"
echo "$out" | grep -q '"id":1' || fail "expense 1 not returned: $out"
echo "$out" | grep -q '"amount":9999' || fail "expense 1 amount wrong: $out"
[ "$(code "$BASE/api/expenses/99")" = 404 ] || fail "unknown expense not 404"
echo ok
