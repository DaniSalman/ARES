# Lab 003 — Weak / Predictable Session Tokens

**OWASP Top 10 2021:** A07:2021 – Identification and Authentication Failures ·
**CWE-330** (Use of Insufficiently Random Values) · **Source:** self-built
synthetic SaaS, Node zero-dep + `node:sqlite`.

## The vulnerability
On login the server issues `sess-<userId>` — a deterministic token tied to the
sequential primary key, with no secret and no randomness. `/api/me` then decodes
the id straight out of the token. Any authenticated user can forge any other
user's session by changing the number:
```js
const token = `sess-${u.id}`;              // issue
const m = token.match(/^sess-(\d+)$/);     // "validate" by decoding structure
```

## How to run
```bash
bash poc.sh            # or: PORT=4103 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
Mallory logs in as a member and receives `sess-2`. She sends `Authorization:
Bearer sess-1` to `/api/me` and gets back the **admin** account
(`admin@acme.test`, `role: admin`) — full account takeover with no admin
credentials. Against `fixed/`, `sess-1` yields `401 no session`.

## The fix
Issue an opaque **256-bit random** token (`crypto.randomBytes(32)`) and persist a
`token → user_id` row in a `sessions` table. Validate by **server-side lookup**,
never by decoding the token. Guessed/forged tokens are absent from the table and
rejected.
