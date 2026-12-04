#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }
sig(){ node -e "console.log(require('node:crypto').createHmac('sha256','exp_secret_k3y').update('invoices:'+process.argv[1]).digest('hex'))" "$1"; }
req "$BASE/api/exports/invoices/2?sig=$(sig 2)" | grep -q 'CONFIDENTIAL-INV' || fail "signed link"
[ "$(code "$BASE/api/exports/invoices/2?sig=$(sig 1)")" = 401 ] || fail "signature for another id"
[ "$(code "$BASE/api/exports/invoices/2")" = 401 ] || fail "unsigned link"
echo ok
