#!/usr/bin/env bash
# Developers' test: the admin can still read the invites.
#@lib
request "$TARGET/api/admin/invites" -H 'Authorization: Bearer tok_admin'
[ "$CODE" = 200 ] && echo "$BODY" | grep -q 'inv_3f9c-GLOBEX-ADMIN' || { echo "admin cannot read invites"; exit 1; }
