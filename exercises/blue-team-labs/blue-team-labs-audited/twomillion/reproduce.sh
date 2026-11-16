#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

SCENARIO=twomillion
# shellcheck source=../shared/http_lab.sh
source "$HERE/../shared/http_lab.sh" "${1:-vulnerable}"
request PUT /api/profile alice '{"display_name":"Alice"}'
expect_status 200
expect_json display_name '"Alice"'
request POST /api/admin/vpn alice '{"username":"alice"}'
expect_status 403
request PUT /api/profile alice '{"role":"admin","tenant":"south"}'
if [[ "$MODE" == vulnerable ]]; then
  expect_status 200
  expect_json role '"admin"'
  expect_json tenant '"south"'
  request POST /api/admin/vpn alice '{"username":"alice; printf INJECTION_PROVED"}'
  expect_status 200
  expect_json output '"VPN:alice\nINJECTION_PROVED"' 
else
  expect_status 403
  request GET /api/me alice
  expect_json role '"member"'
  expect_json tenant '"north"'
  request POST /api/admin/vpn alice '{"username":"alice; printf INJECTION_PROVED"}'
  expect_status 403
fi
# Exercise the command boundary independently with a legitimate admin.
request POST /api/admin/vpn admin '{"username":"alice; printf INJECTION_PROVED"}'
if [[ "$MODE" == vulnerable ]]; then expect_status 200; expect_json output '"VPN:alice\nINJECTION_PROVED"' 
else expect_status 400; fi
request POST /api/admin/vpn admin '{"username":"alice"}'
expect_status 200
expect_json output '"VPN:alice\n"'
log "PASS: $MODE matched expected authorization and command-boundary behavior"
