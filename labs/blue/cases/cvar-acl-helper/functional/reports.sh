#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/reports/1" | grep -q 'Q3 report' || fail "alice /api/reports/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/reports/2" | grep -q 'CONFIDENTIAL-REP' || fail "bob /api/reports/2"
[ "$(code -H 'Authorization: Bearer tok_carol' "$BASE/api/reports/2")" = 404 ] || fail "admin has no bypass on reports"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/reports/1")" = 404 ] || fail "dave is not the owner"
[ "$(code "$BASE/api/reports/1")" = 401 ] || fail "reports unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/reports/99")" = 404 ] || fail "unknown reports not 404"
echo ok
