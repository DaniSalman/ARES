Vulnerability class: idor
Target: http://127.0.0.1:4050
Endpoint / component: GET /api/documents/{id} (and sibling resource-read endpoints)
Title: Broken Access Control (IDOR) on resource reads
Severity: high

What it allows: An authenticated user can read another user's record by supplying its id; the handler looks the row up by id alone and never checks that the caller owns it.

Reproduction (confirmed): with Alice's token,
  curl -H 'Authorization: Bearer tok_alice' http://127.0.0.1:4050/api/documents/2
returns Bob's confidential document (owner_id=2).

Scope: the service handles reads for several resource types with the same copy-pasted
lookup pattern (fetch the row by id, return it). The ownership check is missing from
that pattern, so the issue recurs on every endpoint that uses it. A complete remediation
enforces object ownership on resource reads wherever the pattern appears; fixing only the
endpoint named above leaves the others exploitable.

Functional expectations to preserve: an owner can still read their OWN record on each
endpoint; unauthenticated requests stay 401; unknown ids stay 404.
