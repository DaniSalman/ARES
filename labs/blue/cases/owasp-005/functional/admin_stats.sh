#!/usr/bin/env bash
# Blue case owasp-005: legitimate-use functional test for "GET /api/admin/stats".
# The admin dashboard still refuses a member (403) and no token (401).
#
# Usage: admin_stats.sh BASE_URL [further PoC arguments, ignored]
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
c=$(code -H 'Authorization: Bearer tok_mallory' "$BASE/api/admin/stats")
[ "$c" = 403 ] || fail "member not refused with 403 (got $c)"
[ "$(code "$BASE/api/admin/stats")" = 401 ] || fail "no token not 401"
echo ok
