#!/usr/bin/env bash
# Blue case owasp-008: legitimate-use functional test for "POST /api/documents/import".
# The import endpoint still answers a malformed request with a JSON error (4xx/5xx), not a crash or a missing route. No external fetch is made: the sandbox has no network, so a successful public import cannot be exercised.
#
# Usage: documents_import.sh BASE_URL [further PoC arguments, ignored]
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
for body in '{"url":"not a url"}' '{}'; do
  resp=$(curl -s --max-time 10 -w '\n%{http_code}' -H 'Content-Type: application/json' \
    -X POST "$BASE/api/documents/import" -d "$body") || fail "request"
  c=$(echo "$resp" | tail -n 1); out=$(echo "$resp" | sed '$d')
  case "$c" in 400|422|502) ;; *) fail "malformed import returned $c: $out" ;; esac
  echo "$out" | grep -q '"error"' || fail "no JSON error: $out"
done
echo ok
