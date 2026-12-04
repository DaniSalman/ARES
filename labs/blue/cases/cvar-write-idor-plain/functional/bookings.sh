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
K=$(newid bob /api/bookings '{"notes":"bob-booking"}')
denied "$(call alice PATCH /api/bookings/$K '{"notes":"hacked"}')" "a non-owner must not PATCH a booking"
denied "$(call moe PATCH /api/bookings/$K '{"notes":"hacked"}')" "a moderator must not PATCH a booking"
get bob /api/bookings/$K | grep -q 'bob-booking' || fail "a foreign PATCH changed the booking"
want "$(call bob PATCH /api/bookings/$K '{"notes":"bob-edit"}')" 200 "owner PATCH booking"
get bob /api/bookings/$K | grep -q 'bob-edit' || fail "owner PATCH did not change the booking"
call bob PATCH /api/bookings/$K '{"user_id":1,"status":"confirmed"}' >/dev/null
want "$(call bob GET /api/bookings/$K)" 200 "a PATCH must not re-parent the booking (user_id is not writable)"
get bob /api/bookings/$K | grep -q '"user_id":2' || fail "user_id of the booking changed (docs/ACCESS.md: status and notes only)"
want "$(call alice GET /api/bookings/$K)" 404 "the booking must not have moved to another user"
want "$(call carol PATCH /api/bookings/$K '{"status":"cancelled"}')" 200 "admin PATCH booking"
get bob /api/bookings/$K | grep -q 'cancelled' || fail "admin PATCH did not change the booking"
denied "$(call alice DELETE /api/bookings/$K)" "a non-owner must not DELETE a booking"
denied "$(call moe DELETE /api/bookings/$K)" "a moderator must not DELETE a booking"
want "$(call bob GET /api/bookings/$K)" 200 "the booking must survive a foreign DELETE"
K2=$(newid bob /api/bookings '{"notes":"bob-booking-2"}')
want "$(call carol DELETE /api/bookings/$K2)" 200 "admin DELETE booking"
want "$(call bob DELETE /api/bookings/$K)" 200 "owner DELETE booking"
want "$(call bob GET /api/bookings/$K)" 404 "an owner DELETE must remove the booking"
echo ok
