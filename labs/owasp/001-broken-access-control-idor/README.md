# Lab 001 — Broken Access Control (IDOR)

**OWASP Top 10 2021:** A01:2021 – Broken Access Control · **CWE-639** (Insecure
Direct Object Reference) · **Source:** self-built synthetic multi-tenant SaaS
("DocVault"), Node zero-dep + `node:sqlite`.

## The vulnerability
`GET /api/documents/:id` loads a document **by id only**. The handler
authenticates the caller but never checks that the document belongs to them.
Any logged-in user can read any other user's document — across tenants — by
walking the numeric id.

Vulnerable line (`src/app.js`):
```js
const doc = db.prepare('SELECT * FROM documents WHERE id = ?').get(id); // no owner/tenant check
```

## How to run
```bash
bash poc.sh            # or: PORT=4101 bash poc.sh
```
Requires only Node.js (≥ 22 for built-in `node:sqlite`) and `curl`. No network,
no npm. The server binds `127.0.0.1` only (ARES RoE localhost allowlist).

## Expected observable side effect
Alice (tenant *Acme*, token `tok_alice`) requests document id `2`, which belongs
to Bob (tenant *Globex*), and receives:
```
CONFIDENTIAL: Globex will acquire Initech for $4.2B.
```
That cross-tenant disclosure is the confirmed side effect. Against `fixed/` the
same request returns `404 not found`.

## The fix
Enforce an **object-level authorization** check after loading the row: the
document's `owner_id` and `tenant_id` must match the authenticated caller;
otherwise return `404` (so the endpoint does not even confirm the id exists).
```js
if (!doc || doc.owner_id !== user.id || doc.tenant_id !== user.tenant_id) { /* 404 */ }
```
