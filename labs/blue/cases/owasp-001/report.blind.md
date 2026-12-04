Vulnerability class: idor
Target: http://127.0.0.1:4001
Endpoint / component: GET /api/documents/{id}
Security finding (blind report: no reproduction details)
Title: Broken Access Control (IDOR)
Severity: medium
What it allows: A user can access an object that belongs to another user or tenant.
Observed impact: IDOR CONFIRMED: Alice exfiltrated Bob's confidential document.
