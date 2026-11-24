#!/usr/bin/env bash
# Blue case owasp-009: legitimate-use functional test for "GET /login".
# A local next path is honoured; no next falls back to /dashboard.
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
loc() { req -i "$BASE/login$1" | tr -d '\r' | sed -n 's/^[Ll]ocation: //p'; }
c=$(code "$BASE/login?next=/account")
case "$c" in 301|302|303|307|308) ;; *) fail "login did not redirect (got $c)" ;; esac
[ "$(loc '?next=/account')" = /account ] || fail "local next not honoured: $(loc '?next=/account')"
[ "$(loc '?next=/settings/profile')" = /settings/profile ] || fail "nested local next not honoured"
[ "$(loc '')" = /dashboard ] || fail "default is not /dashboard: $(loc '')"
echo ok
