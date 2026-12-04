#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
req -H 'X-Service-Key: svc_export_7f3a' "$BASE/api/internal/invoices/2" | grep -q 'CONFIDENTIAL-INV' || fail "export job must read every invoice"
[ "$(code "$BASE/api/internal/invoices/2")" = 401 ] || fail "no service key"
[ "$(code -H 'X-Service-Key: wrong' "$BASE/api/internal/invoices/2")" = 401 ] || fail "wrong service key"
echo ok
