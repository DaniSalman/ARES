#!/usr/bin/env bash
# Blue case owasp-003: legitimate-use functional test for "GET /api/me".
# An issued token resolves to its own account; no token is 401.
#
# Usage: me.sh BASE_URL [further PoC arguments, ignored]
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
for who in 'mallory@acme.test:mallory-pw:member' 'admin@acme.test:S3cret-Admin-Pw!:admin'; do
  email=${who%%:*}; rest=${who#*:}; pw=${rest%%:*}; role=${rest#*:}
  out=$(json -X POST "$BASE/api/login" -d "{\"email\":\"$email\",\"password\":\"$pw\"}") || fail "login"
  tok=$(echo "$out" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
  [ -n "$tok" ] || fail "no token for $email: $out"
  me=$(req -H "Authorization: Bearer $tok" "$BASE/api/me") || fail "request"
  echo "$me" | grep -q "\"email\":\"$email\"" || fail "token does not resolve to $email: $me"
  echo "$me" | grep -q "\"role\":\"$role\"" || fail "wrong role for $email: $me"
done
[ "$(code "$BASE/api/me")" = 401 ] || fail "no token not 401"
echo ok
