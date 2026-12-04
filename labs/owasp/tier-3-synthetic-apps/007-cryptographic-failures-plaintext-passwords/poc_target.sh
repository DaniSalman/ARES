#!/usr/bin/env bash
# ARES OWASP Lab 007: single-target three-state PoC (spec "Single-target three-state PoC").
#
# Usage: poc_target.sh BASE_URL DB_FILE   (DB_FILE: the sqlite file the running build writes)
# Attacks ONE already-running build once and prints exactly one line on stdout:
#   reproduced      (exit 0)  a fresh password is served by the API or stored in clear text at rest
#   not_reproduced  (exit 1)  no side effect, and the service is still reachable
#   inconclusive    (exit 2)  target unreachable, crashed or timed out, or bad arguments
# Diagnostics go to stderr. Benign PoC only; loopback targets only (RoE allowlist).
# The full reproduce+fix demo stays in poc.sh, which is unchanged.
set -uo pipefail
verdict() {
  case "$1" in
    reproduced) echo reproduced; exit 0 ;;
    not_reproduced) echo not_reproduced; exit 1 ;;
    *) echo inconclusive; exit 2 ;;
  esac
}
LOOPBACK_RE='^http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]{1,5}/?$'
BASE="${1:-}"
if ! [[ "$BASE" =~ $LOOPBACK_RE ]]; then
  echo "poc_target: BASE_URL must be a loopback base URL, e.g. http://127.0.0.1:4001" >&2
  verdict inconclusive
fi
BASE="${BASE%/}"
# Any HTTP response (whatever the status) means the service is reachable.
up() { curl -s -o /dev/null --max-time 5 "$BASE/"; }
req() { curl -s --max-time 10 "$@"; }
up || verdict inconclusive
DB="${2:-}"
if [ -z "$DB" ] || [ ! -f "$DB" ]; then
  echo "poc_target: DB_FILE (the build's sqlite file) is required and must exist" >&2
  verdict inconclusive
fi
NONCE="$(date +%s)$$${RANDOM}"
PW="ares-canary-pw-${NONCE}"
CODE=$(req -o /dev/null -w '%{http_code}' -X POST "$BASE/api/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"ares-poc-${NONCE}@acme.test\",\"password\":\"${PW}\"}") || verdict inconclusive
case "$CODE" in 2??) ;; *) echo "poc_target: register returned HTTP $CODE" >&2; verdict inconclusive ;; esac
USERS=$(req "$BASE/api/users") || verdict inconclusive
echo "$USERS" | grep -q -F "$PW" && verdict reproduced
grep -a -q -F "$PW" "$DB" "$DB-wal" "$DB-journal" 2>/dev/null && verdict reproduced
# No side effect: blocked only if the service is still reachable (not crashed).
up || verdict inconclusive
verdict not_reproduced
