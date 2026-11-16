# Lab 005 — Mass Assignment → Privilege Escalation

**OWASP Top 10 2021:** A08:2021 – Software and Data Integrity Failures (also
A01 Broken Access Control) · **CWE-915** (Improperly Controlled Modification of
Object Attributes) · **Source:** self-built synthetic SaaS, Node zero-dep +
`node:sqlite`.

## The vulnerability
`PATCH /api/profile` writes every key in the JSON body onto the caller's user
row. `role` is just another column, so the body can carry fields the UI never
exposes:
```js
for (const key of Object.keys(body)) {
  if (COLUMNS.includes(key)) db.prepare(`UPDATE users SET ${key}=? WHERE id=?`).run(body[key], user.id);
}
```
A member sends `{"display_name":"Mallory","role":"admin"}` and is promoted.

## How to run
```bash
bash poc.sh            # or: PORT=4105 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
Before the attack, `GET /api/admin/stats` returns `403 admins only` for Mallory.
After the single `PATCH` with `role:admin`, her row shows `"role":"admin"` and
the admin endpoint returns the dashboard secret
(`ADMIN DASHBOARD: 1,284 tenants, $9.3M MRR`). Against `fixed/`, the response
reports `"ignoredFields":["role"]`, her role stays `member`, and the admin
endpoint still returns `403`.

## The fix
Bind only an explicit **allowlist** of user-editable fields
(`USER_EDITABLE = ['display_name']`). Security-sensitive columns such as `role`
are never writable through the self-service endpoint; unknown fields are dropped.
