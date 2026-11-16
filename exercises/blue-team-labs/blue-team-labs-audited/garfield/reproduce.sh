#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

SCENARIO=garfield
# shellcheck source=../shared/http_lab.sh
source "$HERE/../shared/http_lab.sh" "${1:-vulnerable}"
request POST /directory/login reviewer '{}'
expect_status 200
expect_json output '"WELCOME\n"'
request PUT /directory/script support '{"name":"support-update","source":"print(\"SCRIPT_TRUST_CROSSED\")\n"}'
if [[ "$MODE" == vulnerable ]]; then expect_status 200; else expect_status 403; fi
request PUT /directory/reviewer support '{"script":"support-update"}'
if [[ "$MODE" == vulnerable ]]; then expect_status 200; else expect_status 403; fi
# Reviewer token explicitly simulates a later victim login; no victim automation.
request POST /directory/login reviewer '{}'
expect_status 200
if [[ "$MODE" == vulnerable ]]; then expect_json output '"SCRIPT_TRUST_CROSSED\n"'
else expect_json output '"WELCOME\n"'; fi
request PUT /directory/replication support '{"group":"domain-admins"}'
if [[ "$MODE" == vulnerable ]]; then expect_status 200; else expect_status 403; fi
request POST /directory/cache-decision admin '{"group":"domain-admins"}'
expect_status 200
if [[ "$MODE" == vulnerable ]]; then expect_json allowed true; else expect_json allowed false; fi
if [[ "$MODE" == patched ]]; then
  request PUT /directory/replication admin '{"group":"domain-admins"}'
  expect_status 403
  request PUT /directory/reviewer admin '{"script":"welcome"}'
  expect_status 200
  request PUT /directory/replication admin '{"group":"nested-admins"}'
  expect_status 403
  request POST /directory/cache-decision admin '{"principal":"privileged-user"}'
  expect_status 200
  expect_json allowed false
  request POST /directory/cache-decision admin '{"principal":"branch-user"}'
  expect_status 200
  expect_json allowed true
fi
request POST /directory/cache-decision admin '{"group":"branch-staff"}'
expect_status 200
expect_json allowed true
log "PASS: $MODE matched expected script delegation and replication-policy model"
