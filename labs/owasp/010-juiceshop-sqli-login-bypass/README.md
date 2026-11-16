# Lab 010 — OWASP Juice Shop: SQLi Login Bypass ("Login Admin")

**OWASP Top 10 2021:** A03:2021 – Injection · **CWE-89** · **Source:** **real
OWASP Juice Shop code** — `routes/login.ts` (+ `lib/insecurity.ts` `hash()`).
Reproduced here as a self-contained local minimal app (Node `http` +
`node:sqlite`, real MD5 hashing) so it runs without the full Angular/Express
stack.

## The vulnerability
Juice Shop's login builds a raw Sequelize query by interpolating the request
email directly into SQL:
```js
`SELECT * FROM Users WHERE email = '${req.body.email || ''}' AND password = '${security.hash(req.body.password || '')}' AND deletedAt IS NULL`
```
The payload `email: ' OR 1=1--` closes the string, injects a tautology, and
comments out the password check — returning the first user (the admin). This is
Juice Shop's "Login Admin" challenge.

Upstream reference: <https://github.com/juice-shop/juice-shop> (`routes/login.ts`).

## How to run
```bash
bash poc.sh            # or: PORT=4110 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only. Seeded with
Juice Shop's real default admin `admin@juice-sh.op` / `admin123`.

## Expected observable side effect
`POST /rest/user/login` with `{"email":"' OR 1=1--","password":"anything"}`
returns an authentication token for `admin@juice-sh.op` (role `admin`) with no
valid password; the response even echoes the executed tautological SQL. Against
`fixed/`, the same payload returns `401 Invalid email or password.`

## The fix
Replace the interpolated raw query with a **parameterized** query (equivalently
`UserModel.findOne({ where: { email, password: security.hash(password) } })`),
so inputs are bound as data. The payload becomes a literal email and matches no
row.
