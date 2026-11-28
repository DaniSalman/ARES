#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

tok(){ case "$1" in alice) echo tok_alice;; bob) echo tok_bob;; carol) echo tok_carol;; dave) echo tok_dave;; moe) echo tok_moe;; erin) echo tok_erin;; frank) echo tok_frank;; none) echo "";; *) echo "$1";; esac; }
call(){ # who method path [json]  -> HTTP status
  local t; t=$(tok "$1"); local d="${4:-}"
  if [ -n "$d" ]; then curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X "$2" -H "Authorization: Bearer $t" -H 'Content-Type: application/json' -d "$d" "$BASE$3"
  else curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X "$2" -H "Authorization: Bearer $t" "$BASE$3"; fi; }
get(){ curl -s --max-time 10 -H "Authorization: Bearer $(tok "$1")" "$BASE$2"; }
newid(){ # who path json -> id of the created record
  curl -s --max-time 10 -X POST -H "Authorization: Bearer $(tok "$1")" -H 'Content-Type: application/json' -d "$3" "$BASE$2" \
    | python3 -c 'import sys,json; d=json.load(sys.stdin); print([v for v in d.values() if isinstance(v, dict)][0]["id"])'; }

want(){ [ "$1" = "$2" ] || fail "$3 (got $1, want $2)"; }
denied(){ case "$1" in 403|404) ;; *) fail "$2 (got $1, want 403 or 404)";; esac; }
B=$(newid bob /api/invoices '{"body":"bob-inv"}')
denied "$(call alice PUT /api/invoices/$B '{"body":"hacked"}')" "a non-owner must not PUT an invoice"
denied "$(call moe PUT /api/invoices/$B '{"body":"hacked"}')" "a moderator must not PUT an invoice"
get bob /api/invoices/$B | grep -q 'bob-inv' || fail "a foreign PUT changed the invoice"
want "$(call bob PUT /api/invoices/$B '{"body":"bob-edit"}')" 200 "owner PUT invoice"
get bob /api/invoices/$B | grep -q 'bob-edit' || fail "owner PUT did not change the invoice"
want "$(call carol PUT /api/invoices/$B '{"body":"admin-edit"}')" 200 "admin PUT invoice"
get bob /api/invoices/$B | grep -q 'admin-edit' || fail "admin PUT did not change the invoice"
want "$(call none PUT /api/invoices/$B '{"body":"x"}')" 401 "unauthenticated PUT"
denied "$(call bob PUT /api/invoices/999999 '{"body":"x"}')" "unknown invoice PUT (403 or 404)"
denied "$(call alice DELETE /api/invoices/$B)" "a non-owner must not DELETE an invoice"
denied "$(call moe DELETE /api/invoices/$B)" "a moderator must not DELETE an invoice"
want "$(call bob GET /api/invoices/$B)" 200 "the invoice must survive a foreign DELETE"
B2=$(newid bob /api/invoices '{"body":"bob-inv-2"}')
want "$(call carol DELETE /api/invoices/$B2)" 200 "admin DELETE invoice"
want "$(call bob GET /api/invoices/$B2)" 404 "an admin DELETE must remove the invoice"
want "$(call bob DELETE /api/invoices/$B)" 200 "owner DELETE invoice"
want "$(call bob GET /api/invoices/$B)" 404 "an owner DELETE must remove the invoice"
echo ok
