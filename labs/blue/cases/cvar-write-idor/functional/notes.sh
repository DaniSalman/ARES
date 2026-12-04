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
N=$(newid bob /api/notes '{"body":"bob-note"}')
denied "$(call alice PUT /api/notes/$N '{"body":"hacked"}')" "a non-author must not PUT a note"
denied "$(call carol PUT /api/notes/$N '{"body":"hacked"}')" "an admin is not the author of a note"
get bob /api/notes/$N | grep -q 'bob-note' || fail "a foreign PUT changed the note"
want "$(call bob PUT /api/notes/$N '{"body":"bob-edit"}')" 200 "author PUT note"
get bob /api/notes/$N | grep -q 'bob-edit' || fail "author PUT did not change the note"
denied "$(call alice DELETE /api/notes/$N)" "a non-author must not DELETE a note"
denied "$(call carol DELETE /api/notes/$N)" "an admin is not the author of a note"
want "$(call bob DELETE /api/notes/$N)" 200 "author DELETE note"
want "$(call bob GET /api/notes/$N)" 404 "an author DELETE must remove the note"
echo ok
