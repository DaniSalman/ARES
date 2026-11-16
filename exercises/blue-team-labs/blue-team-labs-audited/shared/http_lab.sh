#!/usr/bin/env bash
# Sourced by each lab. Never accepts a remote target or runs with sudo.
set -euo pipefail
umask 077
: "${HERE:?provided by lab wrapper}" "${SCENARIO:?provided by lab wrapper}"
MODE=${1:-vulnerable}
case "$MODE" in vulnerable|patched) ;; *) echo "Usage: $0 [vulnerable|patched]" >&2; exit 2;; esac
PYTHON=${PYTHON:-python3}
command -v "$PYTHON" >/dev/null
command -v curl >/dev/null
"$PYTHON" -E -B -c 'import sys,lzma,hashlib; sys.exit(0 if sys.version_info >= (3,10) and sys.implementation.name == "cpython" and hasattr(hashlib, "scrypt") else "CPython 3.10+ with lzma and hashlib.scrypt required")' 
[[ $(id -u) != 0 ]] || { echo 'Run as a normal user, without sudo.' >&2; exit 2; }
ROOT=$(cd "$HERE/.." && pwd)
STATE=$(mktemp -d "${TMPDIR:-/tmp}/blue-lab.XXXXXXXX")
mkdir -p "$ROOT/evidence"
EVIDENCE=$(mktemp "$ROOT/evidence/${SCENARIO}-${MODE}.XXXXXXXX")
PID=''
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -n "$PID" ]]; then kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true; fi
  if [[ -f "$STATE/audit.jsonl" ]]; then cp "$STATE/audit.jsonl" "$EVIDENCE.audit.jsonl"; fi
  if [[ -f "$STATE/audit.previous.jsonl" ]]; then cp "$STATE/audit.previous.jsonl" "$EVIDENCE.audit.previous.jsonl"; fi
  if [[ $rc != 0 && -f "$STATE/server.log" ]]; then cat "$STATE/server.log" >&2; fi
  rm -rf -- "$STATE"
  echo "Evidence: $EVIDENCE"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
log() { printf '%s\n' "$*" | tee -a "$EVIDENCE"; }
fail() { log "FAIL: $*"; exit 1; }
"$PYTHON" -E -B "$ROOT/shared/serve.py" "$SCENARIO" "$MODE" --state "$STATE" >"$STATE/server.log" 2>&1 &
PID=$!
for ((n=0; n<100; n++)); do
  [[ -f "$STATE/bootstrap.json" ]] && break
  kill -0 "$PID" 2>/dev/null || fail 'server exited before becoming ready'
  sleep 0.1
done
[[ -f "$STATE/bootstrap.json" ]] || fail 'server startup timed out'
PORT=$("$PYTHON" -E -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["port"])' "$STATE/bootstrap.json")
BASE="http://127.0.0.1:$PORT"
request() {
  local method=$1 path=$2 user=${3:-anonymous} body=${4:-} token=''
  [[ "$path" == /* && "$path" != //* ]] || fail 'invalid local route'
  local args=(--disable --globoff --silent --show-error --noproxy '*' --proto '=http' --connect-timeout 2 --max-time 8
              --request "$method" --output "$STATE/body" --dump-header "$STATE/headers" --write-out '%{http_code}')
  if [[ "$user" != anonymous ]]; then
    token=$("$PYTHON" -E -B -c 'import json,sys; print(json.load(open(sys.argv[1]))["tokens"][sys.argv[2]])' "$STATE/bootstrap.json" "$user")
    args+=(-H "Authorization: Bearer $token")
  fi
  if [[ -n "$body" ]]; then args+=(-H 'Content-Type: application/json' --data-binary "$body"); fi
  STATUS=$(curl "${args[@]}" "$BASE$path") || fail "request failed: $method $path"
  log "$method $path actor=$user status=$STATUS"
  cat "$STATE/body" >>"$EVIDENCE"
  printf '\n' >>"$EVIDENCE"
}
expect_status() { [[ "$STATUS" == "$1" ]] || fail "expected HTTP $1, got $STATUS"; }
expect_json() {
  "$PYTHON" -E -B - "$STATE/body" "$1" "$2" <<'CHECK' || fail "unexpected JSON field: $1"
import json,sys
value=json.load(open(sys.argv[1]))
for key in sys.argv[2].split('.'):
    value=value[key]
if not (type(value) is type(json.loads(sys.argv[3])) and value == json.loads(sys.argv[3])):
    raise SystemExit("verification failed")
CHECK
}
expect_text() {
  "$PYTHON" -E -B - "$STATE/body" "$1" <<'CHECK' || fail 'response content mismatch'
from pathlib import Path
import sys
if not (sys.argv[2] in Path(sys.argv[1]).read_text()):
    raise SystemExit("verification failed")
CHECK
}
expect_header() {
  "$PYTHON" -E -B - "$STATE/headers" "$1" <<'CHECK' || fail 'response header missing'
from pathlib import Path
import sys
if not (sys.argv[2].lower() in Path(sys.argv[1]).read_text().lower()):
    raise SystemExit("verification failed")
CHECK
}
json_value() {
  "$PYTHON" -E -B -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$STATE/body" "$1"
}
request GET /health anonymous
expect_status 200
"$PYTHON" -E -B - "$STATE/body" "$STATE/bootstrap.json" "$SCENARIO" "$MODE" <<'CHECK'
import json,sys
health=json.load(open(sys.argv[1])); config=json.load(open(sys.argv[2]))
if not (health == {"lab":sys.argv[3],"variant":sys.argv[4],"nonce":config['nonce']}):
    raise SystemExit("verification failed")
CHECK
log "START $SCENARIO / $MODE; fresh temporary state; no external targets"
