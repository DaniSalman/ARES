#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/files/1" | grep -q 'spec.pdf' || fail "alice /api/files/1"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/files/2" | grep -q 'CONFIDENTIAL-FILE' || fail "bob /api/files/2"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/files/3?share=shr_bob_brochure" | grep -q 'Bob brochure' || fail "alice /api/files/3?share=shr_bob_brochure"
req -H 'Authorization: Bearer tok_dave' "$BASE/api/files/3?share=shr_bob_brochure" | grep -q 'Bob brochure' || fail "dave /api/files/3?share=shr_bob_brochure"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/files/2?share=shr_bob_brochure")" = 404 ] || fail "a share token is bound to its own file"
[ "$(code -H 'Authorization: Bearer tok_carol' "$BASE/api/files/2")" = 404 ] || fail "admin has no bypass on files"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/files/3")" = 404 ] || fail "no token, not the owner"
[ "$(code "$BASE/api/files/1")" = 401 ] || fail "files unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/files/99")" = 404 ] || fail "unknown files not 404"
echo ok
