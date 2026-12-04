#!/usr/bin/env bash
# Blue case owasp-007: legitimate-use functional test for "POST /api/register".
# Registration still succeeds (201) and echoes the e-mail.
#
# Usage: register.sh BASE_URL [further PoC arguments, ignored]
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
NONCE="$(date +%s)$$${RANDOM}"
out=$(json -X POST "$BASE/api/register" -d "{\"email\":\"ares-func-${NONCE}@acme.test\",\"password\":\"pw-${NONCE}\"}") || fail "request"
echo "$out" | grep -q "\"email\":\"ares-func-${NONCE}@acme.test\"" || fail "register failed: $out"
echo ok
