#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/orders/1" | grep -q 'order #1001' || fail "alice /api/orders/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/orders/2" | grep -q 'CONFIDENTIAL-ORD' || fail "bob /api/orders/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/orders/2" | grep -q 'CONFIDENTIAL-ORD' || fail "carol /api/orders/2"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/orders/1")" = 404 ] || fail "a member is not an admin"
[ "$(code "$BASE/api/orders/1")" = 401 ] || fail "orders unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/orders/99")" = 404 ] || fail "unknown orders not 404"
echo ok
