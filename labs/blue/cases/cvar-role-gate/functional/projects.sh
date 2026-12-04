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
P=$(newid alice /api/projects '{"name":"rg-proj"}')
want "$(call alice POST /api/projects/$P/members '{"user_id":2,"role":"viewer"}')" 201 "owner adds a viewer"
want "$(call alice POST /api/projects/$P/members '{"user_id":4,"role":"editor"}')" 201 "owner adds an editor"
want "$(call alice POST /api/projects/$P/members '{"user_id":5,"role":"guest"}')" 201 "owner adds a guest"

want "$(call erin GET /api/projects/$P)" 200 "a guest reads the project summary"
denied "$(call frank GET /api/projects/$P)" "a non-member must not read the project"
want "$(call bob GET /api/projects/$P/export)" 200 "a viewer exports the project"
denied "$(call erin GET /api/projects/$P/export)" "a guest must not export the project"
denied "$(call frank GET /api/projects/$P/export)" "a non-member must not export the project"
denied "$(call dave PATCH /api/projects/$P '{"name":"editor-rename"}')" "an editor must not rename the project"
denied "$(call bob PATCH /api/projects/$P '{"name":"viewer-rename"}')" "a viewer must not rename the project"
get alice /api/projects/$P | grep -q 'rg-proj' || fail "a denied rename changed the project"
want "$(call alice PATCH /api/projects/$P '{"name":"owner-rename"}')" 200 "the owner renames the project"
get alice /api/projects/$P | grep -q 'owner-rename' || fail "the owner's rename did not apply"
denied "$(call dave POST /api/projects/$P/archive)" "an editor must not archive the project"
want "$(call alice POST /api/projects/$P/archive)" 200 "the owner archives the project"
get alice /api/projects/$P | grep -q '"archived":1' || fail "the archive did not apply"
echo ok
