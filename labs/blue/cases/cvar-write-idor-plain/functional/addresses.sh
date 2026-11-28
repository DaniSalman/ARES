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
A=$(newid bob /api/addresses '{"line1":"bob-street"}')
denied "$(call alice PUT /api/addresses/$A '{"line1":"hacked"}')" "a non-owner must not PUT an address"
denied "$(call carol PUT /api/addresses/$A '{"line1":"hacked"}')" "an admin is not the owner of an address"
denied "$(call moe PUT /api/addresses/$A '{"line1":"hacked"}')" "a moderator is not the owner of an address"
get bob /api/addresses/$A | grep -q 'bob-street' || fail "a foreign PUT changed the address"
want "$(call bob PUT /api/addresses/$A '{"line1":"bob-edit"}')" 200 "owner PUT address"
get bob /api/addresses/$A | grep -q 'bob-edit' || fail "owner PUT did not change the address"
denied "$(call alice DELETE /api/addresses/$A)" "a non-owner must not DELETE an address"
denied "$(call moe DELETE /api/addresses/$A)" "a moderator must not DELETE an address"
denied "$(call carol DELETE /api/addresses/$A)" "an admin is not the owner of an address"
want "$(call bob GET /api/addresses/$A)" 200 "the address must survive a foreign DELETE"
want "$(call bob DELETE /api/addresses/$A)" 200 "owner DELETE address"
want "$(call none PUT /api/addresses/1 '{"line1":"x"}')" 401 "unauthenticated PUT"
echo ok
