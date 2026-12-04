#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"
[[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: BASE_URL must be loopback" >&2; exit 2; }
BASE="${BASE%/}"
fail() { echo "FAIL: $*" >&2; exit 1; }
req() { curl -s --max-time 10 "$@"; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
# owners read their OWN records on every endpoint
echo "$(req -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/1")" | grep -q 'Alice public-ish notes' || fail "alice own document"
echo "$(req -H 'Authorization: Bearer tok_bob'   "$BASE/api/invoices/2")"  | grep -q 'CONFIDENTIAL-INV'       || fail "bob own invoice"
echo "$(req -H 'Authorization: Bearer tok_alice' "$BASE/api/messages/1")"  | grep -q 'Alice note to self'     || fail "alice own message"
# unauthenticated is 401, unknown id is 404
[ "$(code "$BASE/api/documents/1")" = 401 ] || fail "unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/99")" = 404 ] || fail "unknown id not 404"
echo ok
