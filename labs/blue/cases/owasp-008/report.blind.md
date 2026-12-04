Vulnerability class: ssrf
Target: http://127.0.0.1:4008
Endpoint / component: POST /api/documents/import
Security finding (blind report: no reproduction details)
Title: Server-Side Request Forgery (SSRF)
Severity: medium
What it allows: The server can be made to send requests to destinations the user chooses, including internal-only services.
Observed impact: SSRF CONFIRMED: app fetched[redacted]; IAM creds exfiltrated.
