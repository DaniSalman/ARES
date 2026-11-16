# Lab 009 — Open Redirect (Express component fixture)

**OWASP Top 10 2021:** A01:2021 – Broken Access Control · **CWE-601** (URL
Redirection to Untrusted Site) · related express-core hardening:
**CVE-2024-29041** · **Source:** a ~30-line host app built around the **real
`express` library** (component fixture, per the task's app table).

## The vulnerability
After login the app bounces the browser to the `next` query parameter, passed
straight into `res.redirect()`:
```js
const next = req.query.next || '/dashboard';
res.redirect(next);              // attacker controls `next`
```
A link like `/login?next=https://evil.example/phish` makes the trusted app issue
a `302` to an attacker site — classic open redirect used for phishing and OAuth
token theft.

## How to run
```bash
bash poc.sh            # or: PORT=4109 bash poc.sh
```
Node.js + `curl`. **Component fixture:** on first run `poc.sh` installs the
pinned `express@4.21.2` from npm (a one-time build-dependency fetch — the only
step that touches the network; `node_modules/` is gitignored). The PoC itself
sends traffic only to `127.0.0.1` and never actually visits `evil.example` — it
only inspects the `Location` header the server returns.

## Expected observable side effect
Vulnerable: `/login?next=https://evil.example/phish` →
`Location: https://evil.example/phish`; `/login?next=//evil.example` →
`Location: //evil.example` (protocol-relative, also off-site). Fixed: both become
`Location: /dashboard`, while a legitimate local path (`/account`) is preserved.

## The fix
Only redirect to a **local, same-site path**: it must start with a single `/`
and must not begin with `//` or `/\` (protocol-relative / backslash tricks the
browser resolves as absolute). Everything else falls back to a safe default; use
an explicit allowlist when off-site redirects are truly required.
