#!/usr/bin/env bash
# Blue case owasp-004: legitimate-use functional test for "POST /api/expenses/:id/transition".
# The full approval chain (submit, manager, finance, pay) still works.
#
# Usage: transition.sh BASE_URL [further PoC arguments, ignored]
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
step() {
  local tok=$1 to=$2 out
  out=$(json -X POST "$BASE/api/expenses/1/transition" -H "Authorization: Bearer $tok" -d "{\"to\":\"$to\"}") || fail "request"
  echo "$out" | grep -q "\"status\":\"$to\"" || fail "legit step to $to by $tok refused: $out"
}
step tok_alice submitted
step tok_carol manager_approved
step tok_dave finance_approved
step tok_dave paid
c=$(code -X POST "$BASE/api/expenses/1/transition" -d '{"to":"paid"}')
[ "$c" = 401 ] || fail "unauthenticated transition not 401 (got $c)"
echo ok
