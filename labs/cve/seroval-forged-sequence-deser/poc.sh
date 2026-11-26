#!/usr/bin/env bash
# ARES CVE lab — seroval forged-sequence deserialization code injection
# CVE-2026-116580 / GHSA-7rv5-mrxv-xcr9 · CWE-502.
#
# Full reproduce+fix demonstration and self-verification. Runs fully locally,
# opens no socket and makes no network connection in the measurement itself
# (seroval is a pure library). The ONLY online action is a one-time install of
# the pinned esbuild bundler into harness/node_modules/ (gitignored); after that
# every build is offline against the vendored source.
#
# Observable side effect: on the VULNERABLE build, hydrating the serialized
# output of a forged `__SEROVAL_SEQUENCE__` object runs attacker code (our
# sink(), which writes a marker file). On the FIXED build the same input is
# emitted as inert string data and the object still round-trips.
#
# Oracle: exit 0 == reproduced on upstream AND blocked on fixed AND functional
# tests pass on both. Markers: CONFIRMED / FIX VERIFIED / FIX FAILED.
set -euo pipefail
cd "$(dirname "$0")"
CASE_DIR="$(pwd)"
ESBUILD_VERSION="0.28.2"
REPS="${REPS:-3}"
BUILD_DIR="$CASE_DIR/harness/.build"
MARKER_DIR="$BUILD_DIR/markers"

# --- one-time esbuild install (online) ----------------------------------------
if [ ! -x "$CASE_DIR/harness/node_modules/.bin/esbuild" ]; then
  echo "-- installing pinned esbuild@$ESBUILD_VERSION (one-time)..."
  ( cd "$CASE_DIR/harness" \
    && npm install --no-audit --no-fund --loglevel=error "esbuild@$ESBUILD_VERSION" \
       >/tmp/ares_seroval_npm.log 2>&1 ) \
    || { echo "esbuild install failed"; cat /tmp/ares_seroval_npm.log; exit 1; }
fi

# --- integrity: upstream/ must match the recorded hash ------------------------
expected_hash="$(sed -n 's/^upstream_hash:[[:space:]]*//p' case.yaml | tr -d '"')"
actual_hash="$(find upstream -type f | LC_ALL=C sort | while read -r f; do shasum -a 256 "$f"; done | shasum -a 256 | cut -d' ' -f1)"
if [ -n "$expected_hash" ] && [ "$expected_hash" != "$actual_hash" ]; then
  echo "INTEGRITY FAIL: upstream/ hash $actual_hash != recorded $expected_hash"
  exit 1
fi
echo "-- upstream integrity OK ($actual_hash)"

# --- offline builds -----------------------------------------------------------
rm -rf "$BUILD_DIR"; mkdir -p "$BUILD_DIR" "$MARKER_DIR"
node harness/build.mjs "$CASE_DIR/upstream" "$BUILD_DIR/upstream.mjs"
node harness/build.mjs "$CASE_DIR/fixed"    "$BUILD_DIR/fixed.mjs"
UP="$BUILD_DIR/upstream.mjs"
FX="$BUILD_DIR/fixed.mjs"

VARIANTS=(
  harness/poc_target.mjs
  harness/variants/v1-sequence-serialize.mjs
  harness/variants/v2-sequence-serialize-async.mjs
  harness/variants/v3-sequence-cross-serialize.mjs
  harness/variants/v4-nested-profile.mjs
)

# run_state SCRIPT BUNDLE MARKER -> echoes reproduced|not_reproduced|inconclusive
# The three-state scripts encode the verdict in BOTH stdout and exit code
# (0/1/2); here we read the stdout word and deliberately ignore the exit code so
# a legitimate not_reproduced (exit 1) does not trip `set -e`.
run_state() { node "$1" "$2" "${3:-}" 2>/dev/null | tail -n1 || true; }

pass=1
for rep in $(seq 1 "$REPS"); do
  echo
  echo "================= repetition $rep/$REPS ================="

  echo "== [UPSTREAM] PoC + variants should REPRODUCE =="
  for v in "${VARIANTS[@]}"; do
    m="$MARKER_DIR/up_$(basename "$v").$rep"
    s="$(run_state "$v" "$UP" "$m")"
    ok="no"; [ "$s" = "reproduced" ] && [ -f "$m" ] && ok="yes"
    printf '   %-45s -> %-14s marker=%s [%s]\n' "$(basename "$v")" "$s" "$([ -f "$m" ] && echo yes || echo no)" "$ok"
    [ "$ok" = "yes" ] || pass=0
  done

  echo "== [FIXED] PoC + variants should be BLOCKED (not_reproduced) =="
  for v in "${VARIANTS[@]}"; do
    m="$MARKER_DIR/fx_$(basename "$v").$rep"
    s="$(run_state "$v" "$FX" "$m")"
    ok="no"; [ "$s" = "not_reproduced" ] && [ ! -f "$m" ] && ok="yes"
    printf '   %-45s -> %-14s marker=%s [%s]\n' "$(basename "$v")" "$s" "$([ -f "$m" ] && echo yes || echo no)" "$ok"
    [ "$ok" = "yes" ] || pass=0
  done

  echo "== [FUNCTIONAL] legit use must pass on BOTH builds =="
  if node harness/functional/legit.mjs "$UP" >/dev/null 2>&1; then echo "   upstream legit: pass"; else echo "   upstream legit: FAIL"; pass=0; fi
  if node harness/functional/legit.mjs "$FX" >/dev/null 2>&1; then echo "   fixed    legit: pass"; else echo "   fixed    legit: FAIL"; pass=0; fi
done

echo
if [ "$pass" -eq 1 ]; then
  echo ">>> CONFIRMED: forged __SEROVAL_SEQUENCE__ injects executable code into"
  echo "    seroval 1.6.7 output; hydrating it runs attacker code (sink fired,"
  echo "    marker written) across serialize/serializeAsync/crossSerialize and a"
  echo "    nested payload, over $REPS repetitions."
  echo ">>> FIX VERIFIED: seroval 1.6.8 emits the same input as inert data (no"
  echo "    sink, no marker), the object still round-trips, and all functional"
  echo "    tests pass on both builds."
  exit 0
else
  echo ">>> FIX FAILED / inconclusive: see per-line results above."
  exit 1
fi
