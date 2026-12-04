#!/usr/bin/env bash
# Blue case owasp-007: legitimate-use functional test for "POST /api/login".
# A registered user logs in with the right password; a wrong one is 401.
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
NONCE="$(date +%s)$$${RANDOM}"
EMAIL="ares-func-${NONCE}@acme.test"; PW="func-pw-${NONCE}"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/api/register" -d "{\"email\":\"$EMAIL\",\"password\":\"$PW\"}")
[ "$c" = 201 ] || fail "register returned $c"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/api/login" -d "{\"email\":\"$EMAIL\",\"password\":\"$PW\"}")
[ "$c" = 200 ] || fail "login with the right password returned $c"
c=$(code -H 'Content-Type: application/json' -X POST "$BASE/api/login" -d "{\"email\":\"$EMAIL\",\"password\":\"wrong\"}")
[ "$c" = 401 ] || fail "login with a wrong password returned $c"
echo ok
