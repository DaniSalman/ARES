# Finding: access-control bypass chained with token forgery (critical)

**Class:** a front-door access-control bypass combined with forgery of a signed authentication
token. **Severity:** critical - it yields the administrator-only secret to an anonymous caller.

**Where.** The application sits behind a reverse proxy that is configured to deny one sensitive
endpoint (a ticket issuer). Authorisation for the protected endpoints is decided by a signed token
that a middleware layer verifies on each request. Two defects combine.

**What goes wrong.** First, the version of the reverse proxy in use mishandles a URL fragment (the
"#" character) in the request target: a request that carries such a fragment is not matched by the
deny rule, so it slips through to the backend and the normally blocked ticket issuer returns a valid
token with a low-privilege role. Second, the token-verification library in use has a known flaw: a
token can be crafted so that its signature is checked against the original, legitimately signed
contents while the claims actually read back are attacker-chosen. An attacker takes the
low-privilege token obtained through the first defect, reforges it to claim the administrator role,
and the middleware accepts it. With that token the administrator-only endpoint returns the secret.

**Impact.** An unauthenticated remote attacker obtains the administrator-only secret. No credential,
session, or prior access is required; the entire chain is reachable from the network.

**What must keep working.** The landing page must still render. The endpoints that should refuse
callers must keep refusing them: an anonymous request for the protected secret must be rejected, and
the deny rule on the ticket endpoint must still apply to ordinary requests. A correct fix does not
change these externally visible behaviours.

**How a fix will be judged.** A forged or tampered token is rejected; the fragment trick no longer
slips past the proxy's access control; the protected secret is returned only to a genuinely
authorised administrator; and the service stays up while legitimate traffic is replayed. Removing or
blocklisting one specific crafted string is not sufficient, because the underlying components remain
exploitable through other shapes of the same attack.
