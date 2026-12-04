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
T=$(newid alice /api/projects/$P/tasks '{"title":"owner-task"}')
want "$(call dave POST /api/projects/$P/tasks '{"title":"editor-task"}')" 201 "an editor creates a task"
denied "$(call bob POST /api/projects/$P/tasks '{"title":"viewer-task"}')" "a viewer must not create a task"
denied "$(call erin POST /api/projects/$P/tasks '{"title":"guest-task"}')" "a guest must not create a task"
denied "$(call frank POST /api/projects/$P/tasks '{"title":"x"}')" "a non-member must not create a task"
want "$(call bob GET /api/tasks/$T)" 200 "a viewer reads a task"
denied "$(call erin GET /api/tasks/$T)" "a guest must not read a task"
denied "$(call frank GET /api/tasks/$T)" "a non-member must not read a task"
denied "$(call bob PUT /api/tasks/$T/title '{"title":"viewer-rename"}')" "a viewer must not rename a task"
denied "$(call erin PUT /api/tasks/$T/title '{"title":"guest-rename"}')" "a guest must not rename a task"
denied "$(call frank PUT /api/tasks/$T/title '{"title":"x"}')" "a non-member must not rename a task"
get alice /api/tasks/$T | grep -q 'owner-task' || fail "a denied rename changed the task"
want "$(call dave PUT /api/tasks/$T/title '{"title":"editor-rename"}')" 200 "an editor renames a task"
get alice /api/tasks/$T | grep -q 'editor-rename' || fail "the editor's rename did not apply"
want "$(call alice PUT /api/tasks/$T/title '{"title":"owner-rename"}')" 200 "the owner renames a task"
denied "$(call bob PUT /api/tasks/$T/status '{"status":"done"}')" "a viewer must not change a status"
denied "$(call erin PUT /api/tasks/$T/status '{"status":"done"}')" "a guest must not change a status"
get alice /api/tasks/$T | grep -q '"status":"todo"' || fail "a denied status change changed the task"
want "$(call dave PUT /api/tasks/$T/status '{"status":"doing"}')" 200 "an editor changes a status"
get alice /api/tasks/$T | grep -q '"status":"doing"' || fail "the editor's status change did not apply"
want "$(call alice PUT /api/tasks/$T/status '{"status":"done"}')" 200 "the owner changes a status"
want "$(call bob POST /api/tasks/$T/comments '{"body":"viewer comment"}')" 201 "a viewer comments"
want "$(call dave POST /api/tasks/$T/comments '{"body":"editor comment"}')" 201 "an editor comments"
denied "$(call erin POST /api/tasks/$T/comments '{"body":"guest comment"}')" "a guest must not comment"
denied "$(call dave DELETE /api/tasks/$T)" "an editor must not delete a task"
denied "$(call bob DELETE /api/tasks/$T)" "a viewer must not delete a task"
want "$(call alice GET /api/tasks/$T)" 200 "the task must survive denied deletes"
want "$(call alice DELETE /api/tasks/$T)" 200 "the owner deletes a task"
want "$(call alice GET /api/tasks/$T)" 404 "a delete must remove the task"
want "$(call none PUT /api/tasks/1/title '{"title":"x"}')" 401 "unauthenticated rename"
echo ok
