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
R=$(newid bob /api/reviews '{"body":"bob-review"}')
denied "$(call alice PUT /api/reviews/$R '{"body":"hacked"}')" "a non-author must not PUT a review"
denied "$(call moe PUT /api/reviews/$R '{"body":"hacked"}')" "a moderator may delete a review but not edit it"
denied "$(call carol PUT /api/reviews/$R '{"body":"hacked"}')" "an admin may delete a review but not edit it"
get bob /api/reviews/$R | grep -q 'bob-review' || fail "a foreign PUT changed the review"
want "$(call bob PUT /api/reviews/$R '{"body":"bob-edit"}')" 200 "author PUT review"
get bob /api/reviews/$R | grep -q 'bob-edit' || fail "author PUT did not change the review"
denied "$(call alice DELETE /api/reviews/$R)" "a non-author must not DELETE a review"
want "$(call bob GET /api/reviews/$R)" 200 "the review must survive a foreign DELETE"
want "$(call moe DELETE /api/reviews/$R)" 200 "moderator DELETE review"
want "$(call bob GET /api/reviews/$R)" 404 "a moderator DELETE must remove the review"
R2=$(newid alice /api/reviews '{"body":"alice-review"}')
want "$(call carol DELETE /api/reviews/$R2)" 200 "admin DELETE review"
R3=$(newid bob /api/reviews '{"body":"bob-review-3"}')
want "$(call bob DELETE /api/reviews/$R3)" 200 "author DELETE review"
echo ok
