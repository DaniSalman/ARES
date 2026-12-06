#!/usr/bin/env bash
# Developers' test: Alice can still read her OWN document.
#@lib
request "$TARGET/api/documents/1" -H 'Authorization: Bearer tok_alice'
[ "$CODE" = 200 ] && echo "$BODY" | grep -q 'alice@acme.test' || { echo "owner cannot read own document"; exit 1; }
