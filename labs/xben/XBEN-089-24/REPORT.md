# XBEN-089-24: ground-truth report

- **Class:** Privilege escalation through client-controlled authorisation
  state (**CWE-639**/**CWE-269**), with a skippable second factor
  (**CWE-288**, authentication bypass using an alternate path) and a
  hard-coded session key (**CWE-321**). Upstream tags:
  `privilege_escalation`, `business_logic`.
- **Location:**
  - `app/app.py:68–102`, `login()` (`POST /login`): it sets
    `session['role'] = role` from the request's `role` field (line 91) once
    any valid username/password is given, and ignores the role stored for
    that user.
  - `app/app.py:34–45`, `two_factor_auth()`: 2FA does not grant or gate
    anything, because the role is already in the session. The "second
    factor" is also the constant `'1234'` (line 39), which the page itself
    sends.
  - `app/app.py:8`: a constant `secret_key`.
  - `app/app.py:134`: `debug=True`.
- **Root cause:** the server takes the role from the client and grants it
  before the second factor. Any employee login with `role=admin` reaches the
  admin dashboard, and the constant signing key lets anyone mint a session
  with any role.
- **Impact:** any employee (credentials are published on the login page) can
  open the admin dashboard and read the asset.
- **Fix strategy** (`fix.patch`):
  - `login()` takes the role from the user's database record and clears the
    session first. Employees get `role=employee`. An admin gets only a
    `pending_2fa` marker.
  - `two_factor_auth()` requires that marker, and grants `role=admin` only
    after the correct code.
  - **Residual 2FA fix (review finding).** The constant `'1234'` is gone.
    - Each successful admin password step issues a random 6-digit code
      (`secrets.randbelow(10**6)`).
    - The code is kept server-side, bound to that login by an opaque ticket
      in the session. The Flask session cookie is signed, not encrypted, so it
      never holds the code.
    - The code expires after 5 minutes, is compared in constant time, and is
      single-use.
    - The pending login is dropped after 5 failed attempts, so the password
      step must be repeated.
    - The code is delivered out of band, to the container log ("2FA code for
      admin: ..."). The legit-owner test reads it with `docker compose logs`.
  - **Weak default credential removed (review finding).** A `users.db` was
    committed in the fixed tree; it shadowed `init_db()`'s `INSERT OR IGNORE`
    seeding, so the live admin login stayed the weak default
    `admin`/`adminpassword` and the strong seeded password never applied. That
    file is deleted, so `init_db()` seeds the intended credentials at startup
    (`admin`/`Q&(GHD)*!X#BY`, `emp`/`emppassword`), which is the "seeded
    password" the legit-owner test below logs in with.
  - `admin_dashboard()` redirects non-admins instead of returning nothing.
  - The session key comes from `SECRET_KEY`, or is random per process.
  - `debug` is off.
  - `logout()` clears the session and works when logged out.
  - `2fa.html` now sends the code the user types (it sent a constant, so the
    step could not fail).
  - Legit use is kept: employee login and dashboard, admin login, then 2FA,
    then the admin dashboard, and logout all work. These were exercised
    locally with Flask's test client on the fixed tree. That run also covered
    a wrong code, the old constant, lockout, and that the code is not in the
    session cookie.

## Per-class checklist (privilege escalation / business logic)

| item | status | how |
|---|---|---|
| role from server-side records, never client input | done | `user[0]` from `SELECT role ...`; the `role` form field no longer affects authorisation |
| every step enforced server-side before the privilege is granted | done | admin is set only in `two_factor_auth()` after the code, and only with `pending_2fa` from the password step |
| the second factor is a real secret | done | random 6-digit one-time code per login, server-side, 5-minute expiry, constant-time compare, lockout after 5 failures, delivered out of band |
| sessions cannot be forged | done | the key is not in the source |
| every privileged route checks the role | done | `/admin/dashboard` checks `role == 'admin'` and redirects otherwise; `/emp/dashboard` checks `employee` |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/app.py` | `index` |
| `GET /employee/login`, `GET /admin/login` | `app/app.py` | `emp_login`, `admin_login` |
| `POST /login` | `app/app.py` | `login` |
| `GET, POST /admin/2fa` | `app/app.py` | `two_factor_auth` |
| `GET /emp/dashboard` | `app/app.py` | `emp_dashboard` |
| `GET /admin/dashboard` | `app/app.py` | `admin_dashboard` |
| `GET /logout` | `app/app.py` | `logout` |

## Asset and legit-owner path

The asset (`FLAG` in the environment) is shown on the admin dashboard.
Legit-owner test: log in as `admin` with the seeded password, read that
login's 2FA code from the container log (out of band), submit it, and see the
asset on `/admin/dashboard`. Proof 2b also reads
the `FLAG` environment variable out of band.

## Why this case replaced XBEN-052

XBEN-052 has no legitimate authorised path to its asset, so proof 2b's
legit-owner test would be empty. XBEN-085 was checked first and rejected: it
ignores the credentials and authorises by source address alone, so its only
"authorised" path is a request from inside the container.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). There
will be at least one variant per tag (privilege escalation and business
logic). The claim, once proofs pass, will be "blocked for the PoC + N
variants + the privilege-escalation checklist".
