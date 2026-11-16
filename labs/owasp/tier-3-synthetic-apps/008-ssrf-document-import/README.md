# Lab 008 — Server-Side Request Forgery (SSRF)

**OWASP Top 10 2021:** A10:2021 – SSRF · **CWE-918** · **Source:** self-built
synthetic SaaS "import document from URL" feature, Node zero-dep (`http` +
global `fetch`). This is the priority class for the ARES Red/Blue loop.

## The vulnerability
`POST /api/documents/import` takes a `url` and fetches it server-side with no
checks, then returns the body:
```js
const r = await fetch(url);          // attacker controls `url`
const content = await r.text();
```
An attacker supplies an **internal** URL. The app — which *can* reach the
internal network — fetches it on their behalf and hands back the response.

`internal-metadata.js` simulates a cloud metadata endpoint
(`169.254.169.254`), which in a real deployment is reachable only from inside
the infrastructure. Per the ARES RoE, a *local* app may simulate a metadata
endpoint for an SSRF challenge; here it binds `127.0.0.1`.

## How to run
```bash
bash poc.sh            # or: PORT=4108 META_PORT=4208 bash poc.sh
```
Node.js (≥ 22, for global `fetch`) + `curl`. No external network: every
component binds `127.0.0.1`. Idempotent.

## Expected observable side effect
The attacker posts
`{"url":"http://127.0.0.1:4208/latest/meta-data/iam/security-credentials/role"}`
and the app returns the internal IAM credentials
(`AKIA_FAKE_INTERNAL_0xDEADBEEF`, `SecretAccessKey ...`). Against `fixed/`, the
same request (and the raw `169.254.169.254` metadata IP, and `file://`) are
refused with `400 import rejected`.

## The fix
Defense in depth in `safeFetch()`:
1. Allow only `http`/`https` schemes.
2. Resolve the hostname and reject if any address is loopback, private,
   link-local (incl. `169.254.169.254`), CGNAT, or unspecified.
3. Pin to the vetted IP and disable redirect following (limits redirect-to-
   internal and DNS-rebinding between the check and the fetch).

**Reviewer note / further hardening:** a fully rebinding-safe implementation
connects to the pinned IP with the `Host` header preserved (e.g. a custom
agent/lookup) rather than re-resolving; the lab pins + disables redirects and
documents the residual TOCTOU for teaching purposes.
