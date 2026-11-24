#!/usr/bin/env bash
# Blue case owasp-005: legitimate-use functional test for "PATCH /api/profile".
# A user can still change their display name; no token is 401.
#
# Usage: profile_patch.sh BASE_URL [further PoC arguments, ignored]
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
out=$(json -X PATCH "$BASE/api/profile" -H 'Authorization: Bearer tok_mallory' -d '{"display_name":"Mallory Q"}') || fail "request"
echo "$out" | grep -q '"display_name":"Mallory Q"' || fail "display name not updated: $out"
echo "$out" | grep -q '"email":"mallory@acme.test"' || fail "profile not returned: $out"
c=$(code -X PATCH "$BASE/api/profile" -d '{"display_name":"x"}')
[ "$c" = 401 ] || fail "unauthenticated patch not 401 (got $c)"
echo ok
