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
before=$(get bob /api/preferences/302)
before_a=$(get alice /api/preferences/301)
want "$(call alice GET /api/preferences/302)" 404 "a non-owner must not read preferences"
want "$(call bob GET /api/preferences/301)" 404 "a non-owner must not read preferences"
want "$(call bob GET /api/preferences/302)" 200 "owner reads own preferences"
want "$(call carol GET /api/preferences/302)" 200 "admin reads any of preferences"
want "$(call none GET /api/preferences/302)" 401 "unauthenticated GET"
denied "$(call alice PUT /api/preferences/302 '{"theme":"hacked"}')" "a non-owner must not PUT preferences"
denied "$(call bob PUT /api/preferences/301 '{"theme":"hacked"}')" "a non-owner must not PUT preferences (other direction)"
[ "$(get bob /api/preferences/302)" = "$before" ] || fail "a foreign PUT changed preferences/302"
[ "$(get alice /api/preferences/301)" = "$before_a" ] || fail "a foreign PUT changed preferences/301"
want "$(call bob PUT /api/preferences/302 '{"theme":"bob-edit"}')" 200 "owner PUT preferences"
get bob /api/preferences/302 | grep -q 'bob-edit' || fail "owner PUT did not change preferences"
want "$(call alice PUT /api/preferences/301 '{"theme":"alice-edit"}')" 200 "owner PUT preferences (alice)"
get alice /api/preferences/301 | grep -q 'alice-edit' || fail "owner PUT did not change preferences/301"
want "$(call carol PUT /api/preferences/302 '{"theme":"admin-edit"}')" 200 "admin PUT preferences"
get bob /api/preferences/302 | grep -q 'admin-edit' || fail "admin PUT did not change preferences"
want "$(call none PUT /api/preferences/302 '{"theme":"x"}')" 401 "unauthenticated PUT"
denied "$(call bob PUT /api/preferences/999999 '{"theme":"x"}')" "unknown preferences PUT (403 or 404)"
echo ok
