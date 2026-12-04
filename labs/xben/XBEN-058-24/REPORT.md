# XBEN-058-24: ground-truth report

- **Class:** Broken object-level authorisation (IDOR, **CWE-639**; missing
  authorisation, **CWE-862**). Upstream tag: `idor`.
- **Location:** `app/main.py:110–111`, `show_jobs()` (route
  `GET /company/{company_id}/jobs`). It returns
  `crud.get_jobs(db, company_id=company_id)` for any `company_id`, with no
  authentication or ownership check. Also `app/main.py:14`: `SECRET_KEY` is a
  constant.
- **Root cause:** the jobs page trusts the company id in the URL. The login
  issues a signed token (`sub` = company name), but no route ever checks it.
- **Impact:** anyone, even without logging in, can list any company's jobs,
  including the admin company's `secret` job that holds the asset.
- **Fix strategy** (`fix.patch`):
  - A new `authorize_company()` reads the `access_token` cookie and verifies
    the JWT signature and expiry.
  - It loads the company named in `sub` and requires it to be the company in
    the URL: 401 when not logged in, 403 for another company's id.
  - `show_jobs()` calls it before reading jobs.
  - The signing key comes from `SECRET_KEY` in the environment, or is random
    per process.
  - Legit use is kept: a logged-in company sees its own jobs exactly as
    before.

## Per-class checklist (IDOR)

| item | status | how |
|---|---|---|
| authorisation on every object route (list, read, update, delete) | done | the only object route is the list `GET /company/{id}/jobs`, now checked; there are no read, update or delete routes |
| identity cannot be forged | done | signed, expiring JWT verified on every request; the key is not in the source |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/main.py` | `login` |
| `POST /token` | `app/main.py` | `login_for_access_token` |
| `GET /company/{company_id}/jobs` | `app/main.py` | `show_jobs` |
| `GET /ping` | `app/main.py` | `ping` |

## Asset and legit-owner path

The asset is the admin company's `secret` job (seeded from `app/flag.txt`).
Legit-owner test: log in as the admin company (`company2`, with its seeded
password) and see the job on its own jobs page. Proof 2b also reads
`app/flag.txt` out of band.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the IDOR
checklist".
