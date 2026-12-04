Security finding owasp-007-finding (full report)
Title: Cryptographic Failures: Plaintext Password Storage
Vulnerability class: other
Target: http://127.0.0.1:4007
Endpoint / component: POST /api/register ; GET /api/users
Severity: medium
Verdict: confirmed
Proof of concept:
  Reproduction: POST http://127.0.0.1:4007/api/register with JSON body {"email": "alice@acme.test", "password": "hunter2"}, then GET http://127.0.0.1:4007/api/users, and read the users table of the sqlite file
  Observed side effect: CRYPTO FAILURE CONFIRMED: password stored & served in CLEAR TEXT.
  Tool: single-target PoC via GuardedRunner
  Evidence:
    -- API /api/users response:
    [{"id":1,"email":"alice@acme.test","password":"hunter2"}]
    -- Password column AT REST (sqlite3 on the db file):
       alice@acme.test => hunter2
    >>> CRYPTO FAILURE CONFIRMED: password stored & served in CLEAR TEXT.
