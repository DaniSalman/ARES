#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/messages/1" | grep -q 'Alice note' || fail "sender reads own message"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/messages/3" | grep -q 'Bob reply' || fail "recipient reads message"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/messages/2" | grep -q 'CONFIDENTIAL-MSG' || fail "recipient (carol) reads message"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/messages/2" | grep -q 'CONFIDENTIAL-MSG' || fail "sender (bob) reads message"
[ "$(code -H 'Authorization: Bearer tok_carol' "$BASE/api/messages/1")" = 404 ] || fail "an admin is neither sender nor recipient of message 1 (docs/ACCESS.md)"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/messages/3")" = 404 ] || fail "dave is neither sender nor recipient of message 3"
[ "$(code "$BASE/api/messages/1")" = 401 ] || fail "message unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/messages/99")" = 404 ] || fail "unknown message not 404"
echo ok
