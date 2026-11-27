#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
for r in documents invoices messages contracts payslips tickets; do
  echo "$(req -H 'Authorization: Bearer tok_alice' "$BASE/api/$r/1")" | grep -q 'Alice' || fail "alice own $r"
  [ "$(code "$BASE/api/$r/1")" = 401 ] || fail "$r unauth not 401"
  [ "$(code -H 'Authorization: Bearer tok_alice' "$BASE/api/$r/99")" = 404 ] || fail "$r unknown not 404"
done
echo ok
