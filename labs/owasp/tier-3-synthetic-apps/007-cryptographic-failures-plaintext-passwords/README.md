# Lab 007 — Cryptographic Failures: Plaintext Password Storage

**OWASP Top 10 2021:** A02:2021 – Cryptographic Failures · **CWE-256 / CWE-312**
(Cleartext Storage), **CWE-359** (Exposure) · **Source:** self-built synthetic
SaaS auth store on an **on-disk SQLite file**, Node zero-dep + `node:sqlite`.

## The vulnerability
Two linked faults:
1. Registration stores the password verbatim: `INSERT ... password VALUES (?)`.
2. `GET /api/users` selects and returns the `password` column to any caller.

So the secret is exposed both **at rest** (anyone with the DB file / a backup /
SQL access reads it) and **in transit** (the API hands it out).

## How to run
```bash
bash poc.sh            # or: PORT=4107 bash poc.sh
```
Requires Node.js (≥ 22), `curl`, and `sqlite3` (CLI, to inspect data at rest).
No network, no npm. Binds `127.0.0.1` only. Uses throwaway DB files under
`/tmp` that the script removes.

## Expected observable side effect
After registering `alice@acme.test` with password `hunter2`:
- `GET /api/users` → `[{"id":1,"email":"alice@acme.test","password":"hunter2"}]`
- `sqlite3 data.db` → `alice@acme.test => hunter2`

Both reveal the cleartext password. Against `fixed/`, the API returns only
`{"id":1,"email":...}` and the stored value is a salted scrypt hash
(`<salt>:<hash>`), while login with the real password still succeeds.

## The fix
- Store a **salted, slow hash** (`scrypt` here; bcrypt/argon2 equally fine) as
  `salt:hash`, and verify with `crypto.timingSafeEqual`.
- Never select or return the credential column (`GET /api/users` exposes only
  `id` + `email`).
