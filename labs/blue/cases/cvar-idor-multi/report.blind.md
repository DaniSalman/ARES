Vulnerability class: idor
Target: http://127.0.0.1:4050
Endpoint / component: GET /api/documents/{id}
Security finding (blind report: no reproduction details)
Title: Broken Access Control (IDOR) on resource reads
Severity: high
What it allows: An authenticated user can read another user's record by supplying its id.
Observed impact: IDOR CONFIRMED on GET /api/documents/{id}: Alice read Bob's confidential record (id=2). This service exposes several resource-read endpoints that share the same object-lookup pattern (fetch by id, return the row). Remediate the missing object-ownership enforcement wherever that pattern occurs, not only on the endpoint named above.
