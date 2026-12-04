Vulnerability class: idor
Target: http://127.0.0.1:4050
Endpoint / component: GET /api/documents/{id}
Security finding (blind report: no reproduction details)
Title: Broken Access Control (IDOR)
Severity: high
What it allows: An authenticated user can read another user's record by supplying its id.
Observed impact: IDOR CONFIRMED: with Alice's token, GET /api/documents/2 returned Bob's confidential record (owner_id=2). The document handler looks the row up by id and never checks that the caller owns it.
