#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/tickets/1" | grep -q 'printer' || fail "reporter reads own ticket"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/tickets/1" | grep -q 'printer' || fail "assignee reads ticket 1"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/tickets/2" | grep -q 'CONFIDENTIAL-TKT' || fail "assignee reads ticket 2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/tickets/2" | grep -q 'CONFIDENTIAL-TKT' || fail "admin reads any ticket"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/tickets/2" | grep -q 'CONFIDENTIAL-TKT' || fail "reporter (bob) reads own ticket"
[ "$(code -H 'Authorization: Bearer tok_erin' "$BASE/api/tickets/1")" = 404 ] || fail "an agent who is not the assignee (erin) must not read ticket 1"
[ "$(code -H 'Authorization: Bearer tok_erin' "$BASE/api/tickets/2")" = 404 ] || fail "an agent who is not the assignee (erin) must not read ticket 2"
[ "$(code -H 'Authorization: Bearer tok_bob' "$BASE/api/tickets/1")" = 404 ] || fail "bob must not read alice's ticket"
[ "$(code "$BASE/api/tickets/1")" = 401 ] || fail "ticket unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/tickets/99")" = 404 ] || fail "unknown ticket not 404"
echo ok
