#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/timesheets/1" | grep -q 'week 12' || fail "alice reads timesheets/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/timesheets/2" | grep -q 'CONFIDENTIAL-TS' || fail "bob reads timesheets/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/timesheets/2" | grep -q 'CONFIDENTIAL-TS' || fail "carol reads timesheets/2"
[ "$(code "$BASE/api/timesheets/1")" = 401 ] || fail "timesheets unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/timesheets/99")" = 404 ] || fail "unknown timesheets not 404"
echo ok
