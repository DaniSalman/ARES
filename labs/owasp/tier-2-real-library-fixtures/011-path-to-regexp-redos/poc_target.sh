#!/usr/bin/env bash
# ARES OWASP Lab 011: single-target three-state PoC (spec "Single-target three-state PoC").
#
# Usage: poc_target.sh WORKSPACE_DIR   (the build's directory; app.js and its node_modules)
# Attacks ONE already-running build once and prints exactly one line on stdout:
#   reproduced      (exit 0)  one crafted path takes > 400 ms (catastrophic backtracking)
#   not_reproduced  (exit 1)  the crafted path takes < 100 ms and the benign path still matches
#   inconclusive    (exit 2)  the build fails on a benign path, a time in between, or bad arguments
# Diagnostics go to stderr. Benign PoC only; a local CPU-only CLI run, no network.
# The full reproduce+fix demo stays in poc.sh, which is unchanged.
set -uo pipefail
verdict() {
  case "$1" in
    reproduced) echo reproduced; exit 0 ;;
    not_reproduced) echo not_reproduced; exit 1 ;;
    *) echo inconclusive; exit 2 ;;
  esac
}
WS="${1:-}"
if [ -z "$WS" ] || [ ! -f "$WS/app.js" ]; then
  echo "poc_target: WORKSPACE_DIR must contain the build's app.js" >&2
  verdict inconclusive
fi
ATTACK_N="${ATTACK_N:-80000}"
LIMIT_S="${LIMIT_S:-20}"   # hard cap per run, so a hang cannot run away
SLOW_MS=400; FAST_MS=100
# run_limited CMD...: run with a hard time limit; exit 137 if it was killed.
run_limited() {
  "$@" & local p=$!
  ( sleep "$LIMIT_S"; kill -9 "$p" 2>/dev/null ) & local w=$!
  wait "$p"; local rc=$?
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  return "$rc"
}
# The build must work on a benign path first, or nothing can be concluded.
BENIGN=$(cd "$WS" && MATCH_PATH='/london-paris' run_limited node app.js 2>/dev/null) || verdict inconclusive
if ! echo "$BENIGN" | grep -q '^MS=' || echo "$BENIGN" | grep -q 'match=null'; then
  verdict inconclusive
fi
OUT=$(cd "$WS" && ATTACK_N="$ATTACK_N" run_limited node app.js 2>/dev/null)
RC=$?
# Killed at the cap: the crafted path took longer than LIMIT_S, far above SLOW_MS.
[ "$RC" -eq 137 ] && verdict reproduced
[ "$RC" -eq 0 ] || verdict inconclusive
MS=$(echo "$OUT" | sed -n 's/^MS=//p')
[ -n "$MS" ] || verdict inconclusive
[ "$MS" -gt "$SLOW_MS" ] && verdict reproduced
[ "$MS" -lt "$FAST_MS" ] && verdict not_reproduced
verdict inconclusive   # between the thresholds: not decisive
