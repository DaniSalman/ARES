# Lab 006 — Broken Function-Level Authorization (BFLA)

**OWASP Top 10 2021:** A01:2021 – Broken Access Control · **OWASP API Security
Top 10: API5:2023** (Broken Function Level Authorization) · **CWE-285** ·
**Source:** self-built synthetic SaaS admin console, Node zero-dep +
`node:sqlite`.

## The vulnerability
`GET /api/admin/invites` checks that the caller is *authenticated* but never
checks that they are *authorized* (an admin). The `/api/admin/` path prefix and
the UI hiding the link are the only "protection":
```js
const user = auth(req);
if (!user) return 401;
// ...no role check...
const rows = db.prepare('SELECT * FROM invites').all();
```
Any member who knows the URL can call it directly.

## How to run
```bash
bash poc.sh            # or: PORT=4106 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
Member Mallory (`tok_mallory`, role `member`) calls the admin route and receives
every tenant's pending invitations **including the secret invite tokens**
(`inv_3f9c-GLOBEX-ADMIN`, `inv_7a21-INITECH-MGR`) — tokens she could redeem to
join other tenants as admin. Against `fixed/` the same call returns
`403 forbidden: admin role required`.

## The fix
Enforce **function-level authorization** on every privileged route: a
`requireRole('admin')` gate runs before the handler and returns `403` for
non-admins. Authentication answers "who are you"; authorization ("may you do
this") must be checked separately and server-side.
