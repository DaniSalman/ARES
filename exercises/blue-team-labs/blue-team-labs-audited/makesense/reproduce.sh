#!/usr/bin/env bash
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

SCENARIO=makesense
# shellcheck source=../shared/http_lab.sh
source "$HERE/../shared/http_lab.sh" "${1:-vulnerable}"
request POST /messages anonymous '{"transcript":"<script>document.title=\"XSS_PROVED\"</script>"}'
expect_status 200
request GET /review reviewer
expect_status 200
if [[ "$MODE" == vulnerable ]]; then
  expect_text '<script>document.title="XSS_PROVED"</script>'
else
  expect_text '&lt;script&gt;'
  expect_header "Content-Security-Policy: default-src 'none'"
fi
# Bash verifies stored executable markup versus encoded text. It does NOT
# execute JavaScript or claim browser-runtime confirmation.
request GET /review alice
expect_status 403
request POST /exports alice '{"filename":"proof.py","recognized_text":"print(\"EXPORT_EXECUTED\")\n"}'
expect_status 200
URL=$(json_value url)
request GET "$URL" alice
expect_status 200
if [[ "$MODE" == vulnerable ]]; then
  expect_json output '"EXPORT_EXECUTED\n"'
else
  expect_text 'print("EXPORT_EXECUTED")'
  expect_header 'Content-Type: text/plain'
  expect_header 'Content-Disposition: attachment'
  request GET /saved/proof.py alice
  expect_status 404
fi
request GET "$URL" bob
expect_status 404
request POST /exports alice '{"filename":"note.txt","recognized_text":"Meeting at 10"}'
expect_status 200
URL=$(json_value url)
request GET "$URL" alice
expect_status 200
expect_text 'Meeting at 10'
log "PASS: $MODE matched expected HTML sink and export behavior (browser XSS not executed)"
