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
D=$(newid bob /api/documents '{"title":"bob-title","body":"bob-doc"}')
denied "$(call alice PUT /api/documents/$D '{"body":"hacked"}')" "a non-owner must not PUT a document"
denied "$(call moe PUT /api/documents/$D '{"body":"hacked"}')" "a moderator must not PUT a document"
get bob /api/documents/$D | grep -q 'bob-doc' || fail "a foreign PUT changed the document"
want "$(call bob PUT /api/documents/$D '{"body":"bob-edit"}')" 200 "owner PUT document"
want "$(call carol PUT /api/documents/$D '{"title":"admin-title"}')" 200 "admin PUT document"
get bob /api/documents/$D | grep -q 'admin-title' || fail "admin PUT did not change the document"
denied "$(call alice DELETE /api/documents/$D)" "a non-owner must not DELETE a document"
denied "$(call dave DELETE /api/documents/$D)" "an agent must not DELETE a document"
denied "$(call moe DELETE /api/documents/$D)" "a moderator must not DELETE a document"
want "$(call bob GET /api/documents/$D)" 200 "the document must survive a foreign DELETE"
D2=$(newid bob /api/documents '{"title":"t2","body":"doc-2"}')
want "$(call carol DELETE /api/documents/$D2)" 200 "admin DELETE document"
want "$(call bob GET /api/documents/$D2)" 404 "an admin DELETE must remove the document"
want "$(call bob DELETE /api/documents/$D)" 200 "owner DELETE document"
want "$(call none DELETE /api/documents/$D)" 401 "unauthenticated DELETE"
echo ok
