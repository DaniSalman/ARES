#!/usr/bin/env bash
# Blue case owasp-011: legitimate-use functional test for "CLI match /:a-:b".
# Legitimate paths still match the route and others do not.
#
# Usage: match_route.sh WORKSPACE_DIR
# Exit 0 = the build still matches legitimate paths correctly; non-zero = it does not.
set -uo pipefail
WS="${1:-}"
[ -f "$WS/app.js" ] || { echo "functional: WORKSPACE_DIR must contain app.js" >&2; exit 2; }
fail() { echo "FAIL: $*" >&2; exit 1; }
run() { (cd "$WS" && MATCH_PATH="$1" node app.js 2>&1); }
out=$(run '/london-paris') || fail "app failed: $out"
echo "$out" | grep -q 'match=true' || fail "/london-paris does not match: $out"
out=$(run '/new-york-boston') || fail "app failed: $out"
echo "$out" | grep -q 'match=true' || fail "/new-york-boston does not match: $out"
out=$(run '/london') || fail "app failed: $out"
echo "$out" | grep -q 'match=false' || fail "/london matches but has no second parameter: $out"
out=$(run '/a-b/c/d') || fail "app failed: $out"
echo "$out" | grep -q 'match=false' || fail "/a-b/c/d matches: $out"
echo ok
