#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/payments/1" | grep -q 'Alice card' || fail "alice reads payments/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/payments/2" | grep -q 'CONFIDENTIAL-PAY' || fail "bob reads payments/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/payments/2" | grep -q 'CONFIDENTIAL-PAY' || fail "carol reads payments/2"
[ "$(code "$BASE/api/payments/1")" = 401 ] || fail "payments unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/payments/99")" = 404 ] || fail "unknown payments not 404"
echo ok
