#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/notes/1" | grep -q 'Alice private' || fail "alice reads notes/1"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/notes/3" | grep -q 'shared with Alice' || fail "alice reads notes/3"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/notes/2" | grep -q 'CONFIDENTIAL-NOTE' || fail "bob reads notes/2"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/notes/3" | grep -q 'shared with Alice' || fail "bob reads notes/3"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/notes/2" | grep -q 'CONFIDENTIAL-NOTE' || fail "carol reads notes/2"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/notes/4")" = 404 ] || fail "note 4 is shared with user 12 only: alice (user 1) must get 404 (exact membership, no substring match)"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/notes/3")" = 404 ] || fail "note 3 is shared with user 1 only: dave must get 404"
[ "$(code -H 'Authorization: Bearer tok_carol' "$BASE/api/notes/4")" = 200 ] || fail "admin reads any note"
[ "$(code "$BASE/api/notes/1")" = 401 ] || fail "notes unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/notes/99")" = 404 ] || fail "unknown notes not 404"
echo ok
