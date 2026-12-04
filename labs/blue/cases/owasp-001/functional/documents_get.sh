#!/usr/bin/env bash
# Blue case owasp-001: legitimate-use functional test for "GET /api/documents/:id".
# Owners read their own documents; missing auth is 401, unknown ids 404.
#
# Usage: documents_get.sh BASE_URL [further PoC arguments, ignored]
# Exit 0 = the route still serves its legitimate use; non-zero = it does not.
# Loopback targets only (docs/RULES_OF_ENGAGEMENT.md).
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"
[[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: BASE_URL must be loopback" >&2; exit 2; }
BASE="${BASE%/}"
fail() { echo "FAIL: $*" >&2; exit 1; }
req() { curl -s --max-time 10 "$@"; }
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
json() { curl -s --max-time 10 -H 'Content-Type: application/json' "$@"; }
out=$(req -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/1") || fail "request"
echo "$out" | grep -q '"title":"Alice Q3 Notes"' || fail "alice cannot read her own document: $out"
echo "$out" | grep -q '"servedTo":"alice@acme.test"' || fail "servedTo missing: $out"
out=$(req -H 'Authorization: Bearer tok_bob' "$BASE/api/documents/2") || fail "request"
echo "$out" | grep -q 'Globex Acquisition Memo' || fail "bob cannot read his own document: $out"
[ "$(code "$BASE/api/documents/1")" = 401 ] || fail "unauthenticated request not 401"
[ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/documents/99")" = 404 ] || fail "unknown id not 404"
echo ok
