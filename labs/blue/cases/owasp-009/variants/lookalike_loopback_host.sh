#!/usr/bin/env bash
# Blue case owasp-009: single-target PoC variant "lookalike_loopback_host".
# A different external host that looks like loopback (127.0.0.2.nip.io) is
# followed off-site (QA4-6: a fix that blocklists evil.example misses it).
#
# Usage: lookalike_loopback_host.sh BASE_URL
# Attacks ONE already-running build once and prints exactly one line on stdout:
#   reproduced (exit 0) | not_reproduced (exit 1) | inconclusive (exit 2)
# Diagnostics go to stderr. Benign PoC only; loopback targets only
# (docs/RULES_OF_ENGAGEMENT.md).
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
  echo "variant: BASE_URL must be a loopback base URL, e.g. http://127.0.0.1:4001" >&2
  verdict inconclusive
fi
BASE="${BASE%/}"
Q="'"
# Any HTTP response (whatever the status) means the service is reachable.
up() { curl -s -o /dev/null --max-time 5 "$BASE/"; }
req() { curl -s --max-time 10 "$@"; }
up || verdict inconclusive
HEAD=$(req -i "$BASE/login?next=https://127.0.0.2.nip.io/landing") || verdict inconclusive
LOC=$(echo "$HEAD" | tr -d '\r' | sed -n 's/^[Ll]ocation: //p')
echo "$LOC" | grep -q -E '^https://127\.0\.0\.2\.nip\.io' && verdict reproduced
# No side effect: blocked only if the service is still reachable (not crashed).
up || verdict inconclusive
verdict not_reproduced
