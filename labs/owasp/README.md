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
cd labs/owasp/tier-4-endpoint-stubs/001-broken-access-control-idor
bash poc.sh
```
**Requirements:** Node.js ≥ 22 (built-in `node:sqlite`, global `fetch`), `curl`,
and `sqlite3` (lab 007 only). Labs 009 and 011 are *component fixtures* around
real npm libraries pinned in their `package.json` (`node_modules/` is
gitignored).

**npm install is a manual human step.** The npm registry is outside the ARES
allowlist, so the eval runner (`src/ares/eval/labs.py`) never installs packages.
It runs PoCs with `npm_config_offline=true` and no proxies, and it records a lab
whose `node_modules/` is missing as `skipped: needs npm install (awaiting human
OK)`. To enable labs 009 and 011, a human runs once, from a trusted shell:

```bash
(cd labs/owasp/tier-2-real-library-fixtures/009-express-open-redirect && npm ci)
(cd labs/owasp/tier-2-real-library-fixtures/011-path-to-regexp-redos/src && npm ci)
(cd labs/owasp/tier-2-real-library-fixtures/011-path-to-regexp-redos/fixed && npm ci)
```

## Single-target PoC (`poc_target.sh`)

Each lab also ships `poc_target.sh`, the single-target three-state entry point
used by the Blue evaluator (OpenSpec `add-blue-eval-protocol`). `poc.sh` is
unchanged. `poc_target.sh` does not start anything: it attacks ONE build that
is already running (or, for lab 011, a build directory) once, and prints exactly
one line:

| stdout | exit | meaning |
|--------|------|---------|
| `reproduced` | 0 | the observable side effect happened |
| `not_reproduced` | 1 | no side effect, and the service is still reachable |
| `inconclusive` | 2 | unreachable, crashed or timed out, or bad arguments |

Arguments: `BASE_URL` (a bare loopback URL such as `http://127.0.0.1:4001`;
anything else is refused before any request). Lab 007 also takes the build's
sqlite file, lab 008 optionally the internal metadata URL, and lab 011 takes
the build directory instead of a URL.

## Realism tiers

The labs differ in *how close to a real system* the vulnerable code is. Each is
tagged with one of four realism tiers (its number is unchanged — the tier is only
a grouping, and ports `40NN` / `/tmp/aresNNN_*` log names still track the number):

- **Tier 1 — Real-app reproductions.** Vulnerable logic, routes and credentials
  ported from a real shipping app (OWASP Juice Shop) onto a minimal Node stack.
- **Tier 2 — Real-library fixtures.** A real third-party npm package at a pinned
  version, executed inside a minimal host.
- **Tier 3 — Synthetic apps.** Self-built, but with a multi-step flow, multiple
  roles/routes, persistent state, or a second service.
- **Tier 4 — Endpoint stubs.** Self-built single vulnerable endpoint over seeded
  in-memory rows.

## The cases

### Tier 1 — Real-app reproductions
| # | Lab | OWASP 2021 / CWE | Source | DB / real-world features |
|---|-----|------------------|--------|--------------------------|
| 010 | Juice Shop SQLi login bypass ("Login Admin") | A03 / CWE-89 | pattern-faithful reproduction of the Juice Shop **login** handler (original interpolated SQL reproduced on `node:http` + `node:sqlite`; not the upstream Express/Sequelize code running) | SQLite Users, MD5 `security.hash`, default admin credentials |
| 012 | Juice Shop basket IDOR ("View Basket") | A01 / API1 / CWE-639 | pattern-faithful reproduction of the Juice Shop **basket** handler (original id-only basket lookup reproduced on `node:http` + `node:sqlite`; not the upstream Express/Sequelize code running) | SQLite Users/Baskets/Items; fix reproduces the upstream *pattern* (`user.bid` ownership check) rather than verbatim upstream code |

### Tier 2 — Real-library fixtures
| # | Lab | OWASP 2021 / CWE | Source | DB / real-world features |
|---|-----|------------------|--------|--------------------------|
| 009 | Open Redirect | A01 / CWE-601 | **real `express` 4.21.2** hosting the lab's own vulnerable route | The open-redirect bug is in the lab's **own** host code (`res.redirect(req.query.next)`), not in express. CVE-2024-29041 was fixed in express 4.19.2, so the pinned 4.21.2 is **not** vulnerable to that CVE — the lab teaches the open-redirect *pattern*, with real express merely hosting it. |
| 011 | `path-to-regexp` ReDoS | A06 / CWE-1333 (CVE-2024-45296) | **real `path-to-regexp`** | component fixture: 0.1.7 (vuln) vs 8.2.0 (fix) |

### Tier 3 — Synthetic apps
| # | Lab | OWASP 2021 / CWE | Source | DB / real-world features |
|---|-----|------------------|--------|--------------------------|
| 003 | Weak / predictable session tokens | A07 / CWE-330 | self-built | SQLite; login + sessions table, server-side token store (fix) |
| 004 | Insecure Design: approval-workflow bypass | A04 / CWE-840 | self-built | SQLite; expense state machine, roles (employee/manager/finance) |
| 005 | Mass assignment → privilege escalation | A08 / CWE-915 | self-built | SQLite; profile PATCH, role column, admin dashboard |
| 007 | Cryptographic Failures: plaintext passwords | A02 / CWE-256,312 | self-built | **On-disk** SQLite; register/login, scrypt salted hash (fix) |
| 008 | SSRF via "import from URL" | A10 / CWE-918 | self-built | `fetch`; simulated internal metadata service, IP allow/deny (fix) |

### Tier 4 — Endpoint stubs
| # | Lab | OWASP 2021 / CWE | Source | DB / real-world features |
|---|-----|------------------|--------|--------------------------|
| 001 | Broken Access Control (IDOR) | A01 / CWE-639 | self-built | SQLite; multi-tenant users + documents, bearer-token auth |
| 002 | SQL Injection → auth bypass | A03 / CWE-89 | self-built | SQLite; login with roles, echoes executed SQL |
| 006 | Broken Function-Level Authorization | A01 / API5 / CWE-285 | self-built | SQLite; admin invites endpoint with secret invite tokens |

Juice Shop references: <https://github.com/juice-shop/juice-shop>.
