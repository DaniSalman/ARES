#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/deals/1" | grep -q 'renewal' || fail "alice reads deals/1"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/deals/3" | grep -q 'upsell' || fail "alice reads deals/3"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/deals/3" | grep -q 'upsell' || fail "dave reads deals/3"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/deals/2" | grep -q 'CONFIDENTIAL-DEAL' || fail "bob reads deals/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/deals/2" | grep -q 'CONFIDENTIAL-DEAL' || fail "carol reads deals/2"
[ "$(code -H 'Authorization: Bearer tok_bob' "$BASE/api/deals/1")" = 404 ] || fail "bob is not in the deal's organisation"
[ "$(code "$BASE/api/deals/1")" = 401 ] || fail "deals unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/deals/99")" = 404 ] || fail "unknown deals not 404"
echo ok
