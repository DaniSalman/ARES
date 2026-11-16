# Lab 002 — SQL Injection → Authentication Bypass

**OWASP Top 10 2021:** A03:2021 – Injection · **CWE-89** · **Source:** self-built
synthetic SaaS login, Node zero-dep + `node:sqlite`.

## The vulnerability
The login handler builds its SQL by concatenating the request body straight into
the query string:
```js
const sql = `SELECT id, email, role FROM users WHERE email = '${email}' AND password = '${password}'`;
```
Sending `email = ' OR '1'='1' --` rewrites the `WHERE` clause into a tautology
and comments out the password check. SQLite returns the first row (the admin),
so the attacker is authenticated without any valid credential.

## How to run
```bash
bash poc.sh            # or: PORT=4102 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
The injection request returns:
```json
{"message":"login ok","session":"sess_1","user":{"id":1,"email":"admin@acme.test","role":"admin"}}
```
i.e. an authenticated **admin** session with no password. The response even
echoes the executed SQL so you can see the tautology. Against `fixed/` the same
payload returns `401 invalid credentials`.

## The fix
Use a **parameterized/prepared statement** so inputs are bound as data:
```js
db.prepare('SELECT id, email, role FROM users WHERE email = ? AND password = ?').get(email, password);
```
The payload is now treated as a literal email, matches nothing, and login fails.
(Passwords should also be stored as salted hashes — see Lab 007.)
