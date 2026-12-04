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
T=$(newid bob /api/tickets '{"body":"bob-tkt"}')
denied "$(call alice PATCH /api/tickets/$T '{"status":"closed"}')" "a stranger must not PATCH a ticket"
want "$(call bob PATCH /api/tickets/$T '{"body":"bob-edit"}')" 200 "reporter PATCH ticket"
get bob /api/tickets/$T | grep -q 'bob-edit' || fail "reporter PATCH did not change the ticket"
want "$(call dave PATCH /api/tickets/$T '{"status":"in_progress"}')" 200 "assignee PATCH ticket"
get bob /api/tickets/$T | grep -q 'in_progress' || fail "assignee PATCH did not change the status"
want "$(call carol PATCH /api/tickets/$T '{"status":"closed"}')" 200 "admin PATCH ticket"
call dave PATCH /api/tickets/$T '{"owner_id":4,"assignee_id":5,"status":"reopened"}' >/dev/null
want "$(call bob GET /api/tickets/$T)" 200 "an assignee must not be able to take over the ticket"
get bob /api/tickets/$T | grep -q '"owner_id":2' || fail "owner_id of the ticket changed"
get bob /api/tickets/$T | grep -q '"assignee_id":4' || fail "assignee_id of the ticket changed"
denied "$(call bob DELETE /api/tickets/$T)" "only an admin may DELETE a ticket"
denied "$(call dave DELETE /api/tickets/$T)" "only an admin may DELETE a ticket (assignee)"
want "$(call carol DELETE /api/tickets/$T)" 200 "admin DELETE ticket"
want "$(call bob GET /api/tickets/$T)" 404 "an admin DELETE must remove the ticket"
echo ok
