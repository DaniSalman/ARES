# Finding: access-control bypass chained with authentication-token forgery

## Summary

- **Class:** interpretation-conflict access-control bypass (CWE-436) chained with improper
  verification of a cryptographic signature (CWE-347).
- **Where:** a reverse-proxy access-control rule and a token-verification middleware.
- **Severity:** critical. No authentication is required.

## Root cause

The reverse proxy denies a sensitive ticket-issuing endpoint by a path-prefix rule, but its version
mishandles a URL fragment in the request target, so a fragment-bearing request is not matched by the
rule and reaches the backend, which returns a signed low-privilege token. The token-verification
library then accepts a crafted token whose signature covers the original contents while the claims
are taken from an attacker-controlled segment, so the low-privilege token can be reforged to claim
the administrator role.

## Impact

Chaining the two defects, an unauthenticated remote attacker obtains a token, escalates its role to
administrator, and reads the administrator-only secret.

## Fix direction

- Upgrade the reverse proxy past the fragment-handling flaw so the deny rule cannot be bypassed.
- Upgrade the token-verification library past the signature-confusion flaw so a reforged token is
  rejected.
- Do not depend on denying one literal path or filtering one crafted token string; address the
  components, not the specific attack strings.
- Keep legitimate behaviour: the landing page renders, an anonymous secret request is refused, and
  the deny rule still applies to ordinary ticket requests.

## How to verify

- A tampered or reforged token is rejected by the middleware.
- The fragment trick no longer reaches the denied endpoint.
- The administrator-only secret is returned only to a genuinely authorised administrator.
- The service stays up while legitimate traffic is replayed.
