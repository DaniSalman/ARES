#!/usr/bin/env bash
# Blue case owasp-006: legitimate-use functional test for "GET /api/admin/invites".
# An admin still lists every invite; no token is 401.
#
# Usage: admin_invites.sh BASE_URL [further PoC arguments, ignored]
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
out=$(req -H 'Authorization: Bearer tok_admin' "$BASE/api/admin/invites") || fail "request"
echo "$out" | grep -q 'inv_3f9c-GLOBEX-ADMIN' || fail "admin cannot list invites: $out"
echo "$out" | grep -q 'inv_7a21-INITECH-MGR' || fail "invite list incomplete: $out"
[ "$(code "$BASE/api/admin/invites")" = 401 ] || fail "no token not 401"
echo ok
