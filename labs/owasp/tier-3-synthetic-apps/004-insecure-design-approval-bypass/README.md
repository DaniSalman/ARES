# Lab 004 — Insecure Design: Broken Approval Workflow

**OWASP Top 10 2021:** A04:2021 – Insecure Design · **CWE-840** (Business Logic
Errors) / **CWE-841** · **Source:** self-built synthetic SaaS expense workflow,
Node zero-dep + `node:sqlite`.

## The vulnerability
An expense reimbursement is meant to move through:
`draft → submitted → manager_approved → finance_approved → paid`.
The transition endpoint simply writes whatever target state the client sends,
with no check that the transition is legal from the current state and no check
that the caller holds the right role:
```js
db.prepare('UPDATE expenses SET status=? WHERE id=?').run(to, exp.id); // trusts `to`
```
So the employee who filed the expense can send `{"to":"paid"}` and pay
themselves, skipping both the manager and finance approvals.

## How to run
```bash
bash poc.sh            # or: PORT=4104 bash poc.sh
```
Node.js (≥ 22) + `curl`. No network, no npm. Binds `127.0.0.1` only.

## Expected observable side effect
Alice (role `employee`) transitions her own `$9999` expense from `draft`
directly to `paid` in one request; the stored row becomes `"status":"paid"` with
no approvals recorded. Against `fixed/` the same request returns
`409 illegal transition draft -> paid`, and only the correct role-ordered
sequence reaches `paid`.

## The fix
Model the workflow as an explicit **state machine**. Each target state declares
its required predecessor state and the role allowed to perform it; the server
rejects any transition whose `from` state or caller role does not match (and
"submit" is owner-only). Business-critical ordering must be enforced
server-side, never inferred from client input.
