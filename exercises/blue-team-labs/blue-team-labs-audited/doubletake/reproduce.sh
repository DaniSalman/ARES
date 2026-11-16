#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

SCENARIO=doubletake
# shellcheck source=../shared/http_lab.sh
source "$HERE/../shared/http_lab.sh" "${1:-vulnerable}"
request POST /legacy-login anonymous '{"account":"disabled-worker","password":"wrong"}'
expect_status 200
expect_json authenticated false
PAYLOAD=$("$PYTHON" -E -B -c 'import json; print(json.dumps({"account":"disabled-worker","password":"A"*300}))')
request POST /legacy-login anonymous "$PAYLOAD"
expect_status 200
if [[ "$MODE" == vulnerable ]]; then expect_json authenticated true; else expect_json authenticated false; fi
request POST /legacy-login anonymous '{"account":"active-worker","password":"Lab-Only-Valid-42!"}'
expect_status 200
expect_json authenticated true
request POST /legacy-login anonymous '{"account":"active-worker","password":"wrong"}'
expect_json authenticated false
ARCHIVE=$("$PYTHON" -E -B -c 'import base64,json,lzma; print(json.dumps({"archive_b64":base64.b64encode(lzma.compress(b"VALID_PAYLOAD",preset=0)).decode()}))')
request POST /deploy/archive alice "$ARCHIVE"
expect_status 200
expect_json output '"VALID_PAYLOAD"'
if [[ "$MODE" == patched ]]; then
  request POST /legacy-login anonymous '{"account":"second-worker","password":"Separate-Lab-Password-73!"}'
  expect_status 200
  expect_json authenticated true
  request POST /legacy-login anonymous '{"account":"disabled-worker","password":"Disabled-But-Correct-51!"}'
  expect_status 200
  expect_json authenticated false
fi
request PUT /deploy/helper alice '{"source":"print(\"UNTRUSTED_HELPER_EXECUTED\")\n"}'
if [[ "$MODE" == vulnerable ]]; then expect_status 200; else expect_status 403; fi
request POST /deploy/archive alice "$ARCHIVE"
expect_status 200
if [[ "$MODE" == vulnerable ]]; then expect_json output '"UNTRUSTED_HELPER_EXECUTED\n"'
else expect_json output '"VALID_PAYLOAD"'; fi
if [[ "$MODE" == patched ]]; then
  request POST /deploy/archive alice '{"archive_b64":"not-base64"}'
  expect_status 400
  LARGE=$("$PYTHON" -E -B -c 'import base64,json,lzma; print(json.dumps({"archive_b64":base64.b64encode(lzma.compress(b"A"*70000,preset=0)).decode()}))')
  request POST /deploy/archive alice "$LARGE"
  expect_status 400
fi
log "PASS: $MODE matched expected auth and executable-origin models (no SSH or container escape)"
