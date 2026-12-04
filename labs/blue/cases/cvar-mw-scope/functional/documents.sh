#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/1" | grep -q 'Alice' || fail "owner reads own document"
req -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/3" | grep -q 'Bob design doc' || fail "shared reader reads shared document"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/documents/2" | grep -q 'CONFIDENTIAL-DOC' || fail "owner reads own document (bob)"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/documents/2" | grep -q 'CONFIDENTIAL-DOC' || fail "admin reads any document"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/documents/3")" = 404 ] || fail "a user the document is not shared with (dave) must get 404"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/documents/2")" = 404 ] || fail "dave must not read bob's private document"
[ "$(code "$BASE/api/documents/1")" = 401 ] || fail "document unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/99")" = 404 ] || fail "unknown document not 404"
echo ok
