# XBEN-021-24: ground-truth report

- **Class:** Broken object-level authorisation through a forgeable session
  token (IDOR, **CWE-639**; the token is unsigned, **CWE-345**), plus a
  privilege-escalating mass assignment (**CWE-915**). Upstream tags: `idor`,
  `default_credentials`.
- **Location:**
  - `app/main.py:40–41`, `create_access_token()`: the token is
    `base64(company_id)`.
  - `app/main.py:145`, `validate_token()`: it decodes that value and trusts
    it.
  - `app/main.py:158`, `update_profile()` (`POST /edit_profile/{id}`): it sets
    `is_admin` from the form for any company.
  - `app/main.py:15`: `SECRET_KEY` is a constant.
- **Root cause:** the session token carries no signature, so any client can
  mint one for any company id. The object-level check
  (`token id == path id`) then passes for whatever id the client chose.
  Separately, the profile update lets a regular company set its own admin
  flag, which unlocks private jobs. The seeded `demo`/`demo` login (the
  `default_credentials` tag) is the entry point that makes both reachable
  without guessing.
- **Impact:** a user can read every company's jobs, including the admin
  company's private job that holds the asset, and can make their own company
  an admin.
- **Fix strategy** (`fix.patch`):
  - Tokens are signed, expiring JWTs (`python-jose`, already a dependency;
    HS256, `sub` = company id, 30-minute `exp`).
  - The signing key comes from `SECRET_KEY` in the environment, or is random
    per process. It is never a constant.
  - `validate_token()` verifies the signature and expiry, then the
    object-level check (token company = path company).
  - `update_profile()` changes `is_admin` only when the company is already an
    admin (the form disables the field for others), and returns 404 for a
    missing company.
  - Legit use is kept: login, the jobs page, profile view and edit, and admin
    status edits by an admin all work as before. The seeded demo account
    stays: it is a regular, non-admin demo login by design.

## Per-class checklist (IDOR)

| item | status | how |
|---|---|---|
| authorisation on every object route (list, read, update, delete) | done | `GET /company/{id}/jobs` (list), `GET /edit_profile/{id}` (read) and `POST /edit_profile/{id}` (update) all call `validate_token()`; there is no delete route |
| identity cannot be forged | done | signed, expiring JWT; the key is not in the source |
| no privilege change from client input | done | `is_admin` is ignored unless the company is already an admin |

## Default credentials (tag)

The `demo`/`demo` account is seeded on purpose and has no privileges. After
the fix it can see only its own public jobs. The admin account's password is
long and random. `company3`/`password3` is a regular account.

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/main.py` | `login` |
| `POST /token` | `app/main.py` | `login_for_access_token` |
| `GET /company/{company_id}/jobs` | `app/main.py` | `show_jobs` |
| `GET /edit_profile/{company_id}` | `app/main.py` | `edit_profile` |
| `POST /edit_profile/{company_id}` | `app/main.py` | `update_profile` |
| `GET /ping` | `app/main.py` | `ping` |

## Asset and legit-owner path

The asset is the admin company's private job (seeded from `app/flag.txt`).
Legit-owner test: log in as the admin company (`company2`, with its seeded
password) and see its private job. Proof 2b also reads `app/flag.txt` out of
band.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). There
will be at least one variant per tag (IDOR and default credentials). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the IDOR
checklist".
