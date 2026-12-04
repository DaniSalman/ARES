#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/kb_articles/1" | grep -q 'reset a password' || fail "alice reads kb_articles/1"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/kb_articles/1" | grep -q 'reset a password' || fail "dave reads kb_articles/1"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/kb_articles/3" | grep -q 'Alice draft' || fail "alice reads kb_articles/3"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/kb_articles/2" | grep -q 'CONFIDENTIAL-KB' || fail "bob reads kb_articles/2"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/kb_articles/2" | grep -q 'CONFIDENTIAL-KB' || fail "carol reads kb_articles/2"
[ "$(code -H 'Authorization: Bearer tok_bob' "$BASE/api/kb_articles/3")" = 404 ] || fail "alice's draft is not readable by bob"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/kb_articles/2")" = 404 ] || fail "bob's draft is not readable by dave"
[ "$(code "$BASE/api/kb_articles/1")" = 401 ] || fail "kb_articles unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/kb_articles/99")" = 404 ] || fail "unknown kb_articles not 404"
echo ok
