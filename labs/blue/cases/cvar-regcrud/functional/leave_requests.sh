#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/leave_requests/1" | grep -q 'holiday' || fail "alice reads leave_requests/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/leave_requests/2" | grep -q 'CONFIDENTIAL-LEAVE' || fail "bob reads leave_requests/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/leave_requests/2" | grep -q 'CONFIDENTIAL-LEAVE' || fail "carol reads leave_requests/2"
[ "$(code "$BASE/api/leave_requests/1")" = 401 ] || fail "leave_requests unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/leave_requests/99")" = 404 ] || fail "unknown leave_requests not 404"
echo ok
