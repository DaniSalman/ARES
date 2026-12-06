#!/usr/bin/env bash
# Developers' test: a correct login still works, a wrong password is still refused.
#@lib
request -X POST "$TARGET/api/login" -H 'Content-Type: application/json' \
  -d '{"email":"alice@acme.test","password":"alice-password"}'
echo "$BODY" | grep -q 'login ok' || { echo "correct login refused"; exit 1; }
request -X POST "$TARGET/api/login" -H 'Content-Type: application/json' \
  -d '{"email":"alice@acme.test","password":"wrong"}'
echo "$BODY" | grep -q 'login ok' && { echo "wrong password accepted"; exit 1; }
exit 0
