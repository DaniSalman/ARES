Vulnerability class: idor
Target: http://127.0.0.1:4012
Endpoint / component: GET /rest/basket/{id}
Security finding (blind report: no reproduction details)
Title: [redacted]: Basket IDOR ("View Basket")
Severity: medium
What it allows: A user can access an object that belongs to another user or tenant.
Observed impact: IDOR CONFIRMED: Jim read the admin's basket (cross-user object access).
