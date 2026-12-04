#!/usr/bin/env bash
set -uo pipefail
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"; [[ "$BASE" =~ $LOOPBACK_RE ]] || { echo "functional: loopback only" >&2; exit 2; }
BASE="${BASE%/}"; fail(){ echo "FAIL: $*" >&2; exit 1; }
req(){ curl -s --max-time 10 "$@"; }
code(){ curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

tok(){ case "$1" in alice) echo tok_alice;; bob) echo tok_bob;; carol) echo tok_carol;; dave) echo tok_dave;; moe) echo tok_moe;; erin) echo tok_erin;; none) echo "";; *) echo "$1";; esac; }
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
C=$(newid bob /api/contacts '{"body":"bob-con"}')
denied "$(call alice PUT /api/contacts/$C '{"body":"hacked"}')" "a user of another organisation must not PUT a contact"
get bob /api/contacts/$C | grep -q 'bob-con' || fail "a foreign PUT changed the contact"
want "$(call moe PUT /api/contacts/$C '{"body":"colleague-edit"}')" 200 "same-organisation PUT contact"
want "$(call bob PUT /api/contacts/$C '{"body":"bob-edit"}')" 200 "owner PUT contact"
get bob /api/contacts/$C | grep -q 'bob-edit' || fail "owner PUT did not change the contact"
denied "$(call alice DELETE /api/contacts/$C)" "a stranger must not DELETE a contact"
denied "$(call moe DELETE /api/contacts/$C)" "a colleague who is not the owner must not DELETE a contact"
C2=$(newid bob /api/contacts '{"body":"bob-con-2"}')
want "$(call carol DELETE /api/contacts/$C2)" 200 "admin DELETE contact"
want "$(call bob DELETE /api/contacts/$C)" 200 "owner DELETE contact"
want "$(call bob GET /api/contacts/$C)" 404 "an owner DELETE must remove the contact"
echo ok
