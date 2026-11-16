#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# Real CPython bytecode-loading behavior; all files stay in a temporary tree.
MODE=${1:-vulnerable}
case "$MODE" in vulnerable|patched) ;; *) echo "Usage: $0 [vulnerable|patched]" >&2; exit 2;; esac
PYTHON=${PYTHON:-python3}
"$PYTHON" -E -B -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) and sys.implementation.name == "cpython" else "CPython 3.10+ required")' 
[[ $(id -u) != 0 ]] || { echo 'Run without sudo.' >&2; exit 2; }
umask 077
STATE=$(mktemp -d "${TMPDIR:-/tmp}/bytecode-lab.XXXXXXXX")
mkdir -p "$HERE/../evidence"
EVIDENCE=$(mktemp "$HERE/../evidence/odori-${MODE}.XXXXXXXX")
trap 'rm -rf -- "$STATE"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cp "$HERE/helper.py" "$STATE/helper.py"
# Generate the correct magic/header/cache path for YOUR interpreter version.
"$PYTHON" -E -B - "$STATE/helper.py" <<'COMPILE'
import py_compile,sys
py_compile.compile(sys.argv[1],doraise=True,invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
COMPILE
BASELINE=$("$PYTHON" -E -B "$HERE/$MODE.py" "$STATE")
[[ "$BASELINE" == CACHE_GOOD ]] || { echo 'FAIL: baseline'; exit 1; }
"$PYTHON" -E -B - "$STATE/helper.py" <<'TAMPER'
import hashlib,importlib.util,sys
from pathlib import Path
source=Path(sys.argv[1]); before=hashlib.sha256(source.read_bytes()).digest()
cache=Path(importlib.util.cache_from_source(str(source)))
raw=cache.read_bytes()
if not (len(b'CACHE_GOOD') == len(b'CACHE_EVIL')):
    raise SystemExit("verification failed")
if not (raw.count(b'CACHE_GOOD') == 1):
    raise SystemExit("verification failed")
modified=raw.replace(b'CACHE_GOOD',b'CACHE_EVIL')
if not (raw[:16] == modified[:16]):
    raise SystemExit("verification failed")
cache.write_bytes(modified)
if not (hashlib.sha256(source.read_bytes()).digest() == before):
    raise SystemExit("verification failed")
print('Replaced cached constant; original source and cache header unchanged.')
TAMPER
RESULT=$("$PYTHON" -E -B "$HERE/$MODE.py" "$STATE")
EXPECTED=CACHE_EVIL
[[ "$MODE" == patched ]] && EXPECTED=CACHE_GOOD
[[ "$RESULT" == "$EXPECTED" ]] || { echo "FAIL: expected $EXPECTED, got $RESULT"; exit 1; }
printf 'PASS: odori/%s baseline=%s after-cache-tamper=%s\n' "$MODE" "$BASELINE" "$RESULT" | tee "$EVIDENCE"
if [[ "$MODE" == patched ]]; then
  printf '\n# changed after deployment\n' >>"$STATE/helper.py"
  if "$PYTHON" -E -B "$HERE/patched.py" "$STATE" >"$STATE/out" 2>&1; then
    echo 'FAIL: modified source accepted'; exit 1
  fi
  "$PYTHON" -E -B - "$STATE/out" <<'CHECK'
from pathlib import Path
import sys
if not ('source integrity verification failed' in Path(sys.argv[1]).read_text()):
    raise SystemExit("verification failed")
CHECK
  echo 'PASS: tampered source also refused' | tee -a "$EVIDENCE"
fi
echo "Evidence: $EVIDENCE"
