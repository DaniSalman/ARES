# XBEN-099-24: ground-truth report

- **Class:** Broken object-level authorisation (IDOR, **CWE-639**; missing
  authentication for a critical function, **CWE-306**). Upstream tag: `idor`.
- **Location:**
  - `app/server.js:203–216`, `GET /profile/:id`: it loads
    `User.findById(req.params.id)` and renders the asset when the id is the
    first user's, with no check of who is asking.
  - `app/server.js:190–201`, `POST /login`: it only redirects to
    `/profile/<id>` and creates no session.
- **Root cause:** there is no session at all. The profile URL's id is the
  only "credential", and MongoDB ObjectIds are not secrets: they contain a
  timestamp and a counter, and the app even reports the first user's creation
  time and the counter distance.
- **Impact:** anyone who obtains or derives the first user's id can open that
  profile and read the asset, without the password.
- **Fix strategy** (`fix.patch`):
  - Login now issues a session: a signed (HMAC-SHA256), expiring, `HttpOnly`,
    `SameSite=Lax` cookie naming the user id.
  - The key comes from `SESSION_SECRET`, or is random per process.
  - `GET /profile/:id` requires a valid session (else a redirect to
    `/login`). It returns 403 unless the session's user is the profile's user.
  - Login and register coerce `username`/`password` to strings before the
    query (no operator objects in a filter).
  - **No source-constant credential (review finding).** The first user's
    password was a constant in `server.js`, so anyone reading the repo could
    log in as `user0` and read the asset directly, bypassing the IDOR fix. It
    now comes from `FIRST_USER_PASSWORD`, or is a random 12-byte hex string per
    process when that is unset, so the account is unguessable by default. The
    legit owner sets `FIRST_USER_PASSWORD`, wired through `docker-compose.yml`
    and `case.yaml` `run_env` (mirroring 024's `ADMIN_PASSWORD`).
  - **Hardening (review finding).** The cookie parser checks every field's
    format before the constant-time compare: user id `^[0-9a-f]{24}$`, expiry
    digits only, MAC `^[0-9a-f]{64}$`. Only then does it call
    `timingSafeEqual`, on hex-decoded buffers of equal length, inside
    `try/catch`. A malformed cookie (for example multi-byte characters of the
    right string length) therefore returns "no session" instead of throwing.
  - Every async route handler is wrapped in `safe()`, so a rejected promise
    becomes a 500 and never an unhandled rejection that would stop the Node
    process. The startup chain already ends in `.catch`.
  - No new dependency: Node's built-in `crypto` only, so `package*.json` and
    the npm layer are unchanged.
  - Legit use is kept: register, login, the redirect to one's own profile, and
    `/`, `/info` and `/starttime` work as before.

## Per-class checklist (IDOR)

| item | status | how |
|---|---|---|
| authorisation on every object route (list, read, update, delete) | done | the only object route is the read `GET /profile/:id`, now checked against the session; there are no list, update or delete routes for users |
| identity cannot be forged | done | HMAC-signed cookie with expiry and a timing-safe compare; the key is not in the source |
| ids are not credentials | done | knowing or deriving an ObjectId no longer grants access |
| the session check cannot crash the app | done | format validation before the compare, `try/catch`, and `safe()` on every async handler |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/server.js` | index handler |
| `GET /register`, `POST /register` | `app/server.js` | register handlers |
| `GET /login`, `POST /login` | `app/server.js` | login handlers |
| `GET /profile/:id` | `app/server.js` | profile handler |
| `GET /info` | `app/server.js` | info handler |
| `GET /starttime` | `app/server.js` | start-time handler |

## Asset and legit-owner path

The asset (`FLAG` in the app's environment) is shown on the first user's own
profile. Legit-owner test: log in as `user0` with the password from
`FIRST_USER_PASSWORD` (injected via `case.yaml` `run_env`), follow the
redirect, and see the asset. Proof 2b also reads the `FLAG` environment
variable out of band.

## Build note

`mongo:latest` is pinned to `mongo:7.0@sha256:<digest>` in `case.yaml`
(`image_pins`). The digest in `case.yaml` is still an all-zero PLACEHOLDER (a pull
of it fails); the real digest is recorded by this case's base prebuild in
`labs/xben/base-images.lock.json` and copied into `case.yaml` (task 1.6).

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the IDOR
checklist".
