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

for _i in $(seq 1 20); do call alice POST /api/projects/1/tasks '{"title":"decoy"}' >/dev/null; done
T=$(newid alice /api/projects/$P/tasks '{"title":"assign-me"}')
denied "$(call bob PUT /api/tasks/$T/assignee '{"assignee_id":2}')" "a viewer must not assign a task"
denied "$(call erin PUT /api/tasks/$T/assignee '{"assignee_id":5}')" "a guest must not assign a task"
denied "$(call frank PUT /api/tasks/$T/assignee '{"assignee_id":6}')" "a non-member must not assign a task"
get alice /api/tasks/$T | grep -q '"assignee_id":null' || fail "a denied assignment changed the task"
want "$(call dave PUT /api/tasks/$T/assignee '{"assignee_id":4}')" 200 "an editor assigns a task"
get alice /api/tasks/$T | grep -q '"assignee_id":4' || fail "the editor's assignment did not apply"
want "$(call alice PUT /api/tasks/$T/assignee '{"assignee_id":1}')" 200 "the owner assigns a task"
get alice /api/tasks/$T | grep -q '"assignee_id":1' || fail "the owner's assignment did not apply"
want "$(call alice PUT /api/tasks/999999/assignee '{"assignee_id":1}')" 404 "unknown task"
echo ok
