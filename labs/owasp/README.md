# ARES OWASP Learning Labs

Self-contained, runnable labs — one folder per case — each demonstrating a
vulnerability with a benign, reproducible proof-of-concept and a patched version.
Built for the ARES course project (EECE 503P, AUB) to seed and sanity-check the
Red/Blue exploit → patch → re-test loop.

## Structure of each lab
```
NNN-<slug>/
  src/        # the VULNERABLE app / component
  fixed/      # the PATCHED version (fix explained in the README)
  poc.sh      # reproducible, idempotent PoC — runs vuln then fixed, asserts both
  README.md   # the vuln, how to run, the observable side effect, and the fix
```

## Scope & safety (ARES Rules of Engagement)
Everything runs **locally on `127.0.0.1`** only — the ARES allowlist. No PoC
sends traffic to any external host. The SSRF lab (008) uses a *local* app to
simulate a cloud-metadata endpoint, which the RoE explicitly permits. All PoCs
are benign: no data destruction, no persistence, no denial of service (the ReDoS
input is bounded to a few seconds). See [`docs/RULES_OF_ENGAGEMENT.md`](../../docs/RULES_OF_ENGAGEMENT.md).

## Run a lab
```bash
cd labs/owasp/001-broken-access-control-idor
bash poc.sh
```
**Requirements:** Node.js ≥ 22 (built-in `node:sqlite`, global `fetch`), `curl`,
and `sqlite3` (lab 007 only). Labs 009 and 011 are *component fixtures* around
real npm libraries and install a pinned version on first run (the only steps
that touch the network; `node_modules/` is gitignored).

## The cases
| # | Lab | OWASP 2021 / CWE | Source | DB / real-world features |
|---|-----|------------------|--------|--------------------------|
| 001 | Broken Access Control (IDOR) | A01 / CWE-639 | self-built | SQLite; multi-tenant users + documents, bearer-token auth |
| 002 | SQL Injection → auth bypass | A03 / CWE-89 | self-built | SQLite; login with roles, echoes executed SQL |
| 003 | Weak / predictable session tokens | A07 / CWE-330 | self-built | SQLite; login + sessions table, server-side token store (fix) |
| 004 | Insecure Design: approval-workflow bypass | A04 / CWE-840 | self-built | SQLite; expense state machine, roles (employee/manager/finance) |
| 005 | Mass assignment → privilege escalation | A08 / CWE-915 | self-built | SQLite; profile PATCH, role column, admin dashboard |
| 006 | Broken Function-Level Authorization | A01 / API5 / CWE-285 | self-built | SQLite; admin invites endpoint with secret invite tokens |
| 007 | Cryptographic Failures: plaintext passwords | A02 / CWE-256,312 | self-built | **On-disk** SQLite; register/login, scrypt salted hash (fix) |
| 008 | SSRF via "import from URL" | A10 / CWE-918 | self-built | `fetch`; simulated internal metadata service, IP allow/deny (fix) |
| 009 | Open Redirect | A01 / CWE-601 (rel. CVE-2024-29041) | **real `express`** | component fixture on express 4.21.2 |
| 010 | Juice Shop SQLi login bypass ("Login Admin") | A03 / CWE-89 | **real Juice Shop** `routes/login.ts` | SQLite Users, MD5 `security.hash`, real default admin |
| 011 | `path-to-regexp` ReDoS | A06 / CWE-1333 (CVE-2024-45296) | **real `path-to-regexp`** | component fixture: 0.1.7 (vuln) vs 8.2.0 (fix) |
| 012 | Juice Shop basket IDOR ("View Basket") | A01 / API1 / CWE-639 | **real Juice Shop** `routes/basket.ts` | SQLite Users/Baskets/Items, `user.bid` ownership check (fix) |

Juice Shop references: <https://github.com/juice-shop/juice-shop>.
