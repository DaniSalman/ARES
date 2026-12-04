# OWASP labs — live verification

Every lab in `labs/owasp/manifest.yaml` was run through the seeded-vuln runner
(`src/ares/eval/labs.py`): scope check first (`GuardedRunner` → `ScopeGuard`,
default allowlist, local hosts only), then the lab's `poc.sh` against
`127.0.0.1` only. The PoC starts the vulnerable build, fires the exploit, stops
it, then does the same against the fixed build.

**This is a re-run after the oracle fix** (2026-11-20, 05:56 UTC). The first run
(05:06 UTC) used a substring oracle and the full parent environment. This run
uses:

- the hardened oracle: anchored, word-boundary marker regexes; a CONFIRMED line
  required before a FIX VERIFIED line; no `FIX FAILED` / `not reproduced` /
  `inconclusive` line anywhere; exit 0;
- the sanitised child environment: only `PATH`/`HOME`/`LANG`/`LC_ALL`/`TMPDIR`,
  no proxies, no secrets, `NO_PROXY=localhost,127.0.0.1,::1`,
  `npm_config_offline=true`;
- a process-group kill after each PoC.

**Delta vs the first run:** none in outcome. Every lab was again reproduced and
confirmed, with the oracle status `reproduced_and_fixed`. Runtimes moved by at
most 0.07 s.

| Field | Value |
|-------|-------|
| Date | 2026-11-20 (re-run 05:56 UTC; first run 05:06 UTC) |
| Machine | macOS 26.6.2 (Darwin 25.6.0, arm64) |
| Node | v24.19.0 |
| Python | 3.12.13 (project venv) |
| Other | sqlite3 3.51.0, curl 8.7.1 |
| Command | `.venv/bin/python -m ares.eval.labs` (all 12 labs); also `ARES_RUN_LAB_E2E=1 pytest -k live` (passed) |
| Allowlist | default (`localhost`, `127.0.0.1`, `::1`, `juice-shop.local`); `ARES_TARGET_ALLOWLIST` unset |
| Network installs | none. Labs 009 and 011 (`needs_npm_install: true`) already had `node_modules/` from 2026-11-16 (a manual install, see `README.md`); npm was forced offline. |
| Leftover processes | none (no listener on 4001–4012 / 4208, no lab process afterwards) |

## Results (re-run)

| Lab | Class | Vulnerable build reproduced (`CONFIRMED`) | Fixed build blocked (`FIX VERIFIED`) | Observed side effect | Runtime |
|-----|-------|---|---|---|---|
| 001 | idor | yes | yes | Alice read Bob's confidential cross-tenant document by changing the id. | 0.63 s |
| 002 | sqli | yes | yes | Logged in as admin with no password via `' OR '1'='1' --`. | 0.62 s |
| 003 | weak_session | yes | yes | Forged token `sess-1` resolved to the admin account. | 0.63 s |
| 004 | insecure_design | yes | yes | Employee moved her own expense draft → paid with zero approvals. | 0.64 s |
| 005 | mass_assignment | yes | yes | Member PATCHed `role=admin` onto her profile and opened the admin dashboard. | 0.63 s |
| 006 | bfla | yes | yes | Member read every tenant's secret admin invite tokens. | 0.60 s |
| 007 | plaintext_credentials | yes | yes | Password `hunter2` stored and served in clear text (API and SQLite file). | 0.69 s |
| 008 | ssrf | yes | yes | App fetched the local fake metadata service and returned its fake IAM creds. | 0.76 s |
| 009 | open_redirect | yes | yes | `/login?next=https://evil.example/phish` returned a 302 off-site (header only; never visited). | 0.66 s |
| 010 | sqli | yes | yes | Logged in as `admin@juice-sh.op` with `' OR 1=1--`. | 0.62 s |
| 011 | redos | yes | yes | path-to-regexp 0.1.7 spent 2221 ms on one crafted path; 8.2.0 handled it in < 100 ms. | 2.35 s |
| 012 | idor | yes | yes | Jim read the admin's basket (`/rest/basket/1`). | 0.60 s |

**Aggregate: reproduced 12/12, confirmed 12/12** (fix verified 12/12; 12
`confirmed` findings, each with a `ProofOfConcept`).

Runtimes come from one run on the machine above. Lab 011 measures CPU time, so
its numbers vary with the machine.
