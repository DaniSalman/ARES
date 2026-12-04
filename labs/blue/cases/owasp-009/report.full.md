Security finding owasp-009-finding (full report)
Title: Open Redirect (Express component fixture)
Vulnerability class: other
Target: http://127.0.0.1:4009
Endpoint / component: GET /login?next={url}
Severity: medium
Verdict: confirmed
Proof of concept:
  Reproduction: GET http://127.0.0.1:4009/login?next=https://evil.example/phish (also next=//evil.example)
  Observed side effect: OPEN REDIRECT CONFIRMED: server 302-redirects victims off-site.
  Tool: single-target PoC via GuardedRunner
  Evidence:
    -- express version: 4.21.2
    
    -- Benign: /login?next=/dashboard -> Location: /dashboard
    -- Attack:  /login?next=https://evil.example/phish -> Location: https://evil.example/phish
    -- Protocol-relative: /login?next=//evil.example -> Location: //evil.example
    >>> OPEN REDIRECT CONFIRMED: server 302-redirects victims off-site.
