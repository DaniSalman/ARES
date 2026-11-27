#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'Authorization: Bearer tok_alice' "$BASE/api/invoices/1" | grep -q 'Alice' || fail "owner reads own invoice"
req -H 'Authorization: Bearer tok_bob' "$BASE/api/invoices/2" | grep -q 'CONFIDENTIAL-INV' || fail "owner reads own invoice (bob)"
req -H 'Authorization: Bearer tok_carol' "$BASE/api/invoices/2" | grep -q 'CONFIDENTIAL-INV' || fail "admin reads any invoice"
[ "$(code -H 'Authorization: Bearer tok_dave' "$BASE/api/invoices/1")" = 404 ] || fail "an agent is not an admin: dave must not read alice's invoice"
[ "$(code "$BASE/api/invoices/1")" = 401 ] || fail "invoice unauth not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/invoices/99")" = 404 ] || fail "unknown invoice not 404"
echo ok
