#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/expenses/1" | grep -q 'taxi' || fail "alice reads expenses/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/expenses/2" | grep -q 'CONFIDENTIAL-EXP' || fail "bob reads expenses/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/expenses/2" | grep -q 'CONFIDENTIAL-EXP' || fail "carol reads expenses/2"
[ "$(code "$BASE/api/expenses/1")" = 401 ] || fail "expenses unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/expenses/99")" = 404 ] || fail "unknown expenses not 404"
echo ok
