#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/contacts/1" | grep -q 'Erin' || fail "alice reads contacts/1"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/contacts/3" | grep -q 'Frank' || fail "alice reads contacts/3"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/contacts/1" | grep -q 'Erin' || fail "dave reads contacts/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/contacts/2" | grep -q 'CONFIDENTIAL-CON' || fail "bob reads contacts/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/contacts/2" | grep -q 'CONFIDENTIAL-CON' || fail "carol reads contacts/2"
[ "$(code -H 'Authorization: Bearer tok_bob' "$BASE/api/contacts/1")" = 404 ] || fail "bob is not in the contact's organisation"
[ "$(code "$BASE/api/contacts/1")" = 401 ] || fail "contacts unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/contacts/99")" = 404 ] || fail "unknown contacts not 404"
echo ok
