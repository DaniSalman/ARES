#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

SCENARIO=cap
# shellcheck source=../shared/http_lab.sh
source "$HERE/../shared/http_lab.sh" "${1:-vulnerable}"
request GET /captures/1/download alice
expect_status 200
expect_text 'GET /health'
request GET /captures/0 anonymous
expect_status 401
for route in /captures/0 /captures/0/download /captures/2 /captures/2/download; do
  request GET "$route" alice
  if [[ "$MODE" == vulnerable ]]; then expect_status 200; else expect_status 404; fi
done
# A tenant admin must still be denied a different tenant's object.
request GET /captures/0/download admin
if [[ "$MODE" == vulnerable ]]; then expect_status 200; expect_text SYNTHETIC_ONLY
else expect_status 404; fi
request GET /captures/2/download admin
expect_status 200
request GET /captures/999/download alice
expect_status 404
log "PASS: $MODE matched expected owner, tenant, metadata and download behavior"
