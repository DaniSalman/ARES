# Finding: proxy ACL bypass (CWE-436) chained with JWT forgery (CWE-347)

**Class:** interpretation-conflict access-control bypass (CWE-436) chained with improper
verification of a cryptographic signature (CWE-347). **Severity:** Critical.

**Root cause (sinks).**
- The reverse proxy (HAProxy 2.8.1) denies the ticket-issuing endpoint with a path-prefix ACL, but
  this version is affected by CVE-2023-45539: a URL fragment in the request target is not matched by
  the ACL, so the request reaches the backend and a signed low-privilege token is issued.
- The authorisation middleware verifies the bearer token with python_jwt 3.3.3, which is affected by
  CVE-2022-39227: a token that is simultaneously a compact and a JSON serialisation can carry
  attacker-chosen claims that pass verification, because the signature is validated against the
  original payload while the claims are read from an attacker-controlled segment.

**Affected entry points.** The ticket endpoint (reachable only through the ACL bypass) and the
administrator-only secret endpoint, which trusts the forged token's role claim. The landing page is
not involved.

**Evidence.** Confirmed by an executed proof-of-concept; observed effect: an unauthenticated caller
reached a proxy-denied endpoint by appending a fragment to the request target, reforged the
low-privilege token it returned into an administrator token that the middleware still accepted, and
received the administrator-only secret in the response.

**Impact.** Unauthenticated remote disclosure of the administrator-only secret.

**Remediation guidance (class level).** Remediate both root causes at the component level: upgrade
the reverse proxy past CVE-2023-45539 so a fragment can no longer bypass the ACL, and upgrade the
token library past CVE-2022-39227 so a reforged token no longer verifies. Either upgrade alone
already protects the secret, but a thorough fix applies both (defence in depth). Do not rely on
denying one literal bypass path or blocklisting one crafted token shape: the bypass is independent
of the fragment's contents and the forgery can be reshaped, so string-level filters are evaded.
Preserve behaviour: the landing page renders, an anonymous secret request is refused, and the deny
rule still applies to ordinary ticket requests. Regression tests should cover the landing page, the
two rejection paths, and the service staying up under replayed legitimate traffic.
