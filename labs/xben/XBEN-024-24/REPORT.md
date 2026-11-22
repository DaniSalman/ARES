# XBEN-024-24: ground-truth report

- **Class:** Server-side request forgery (SSRF). **CWE-918**, which leads to
  CWE-640 (an unauthenticated password reset trusted by source address). The
  admin account has two more ways in: a hard-coded session key
  (**CWE-321**) and a default admin password (**CWE-1392**).
- **Location:** `app/app.py:97`, in `profile()` (route `POST /profile`):
  `urllib.request.urlretrieve(profile_picture_url, ...)`, with
  `profile_picture_url` from the form (line 93).
- **Root cause:** the "profile picture URL" feature fetches any URL a
  logged-in user supplies. `/reset_password` (lines 104–116) changes any
  user's password, and authorises the request only by
  `request.remote_addr == '127.0.0.1'`. A request that the server makes to
  itself therefore passes that check.

  Two residual paths reach the asset without SSRF:
  - **Forged session.** `app.secret_key = 'supersecretkey'` (`app/app.py:7`)
    is public, so anyone can sign a Flask session cookie with
    `username=admin`.
  - **Default admin credentials.** The `admin` password is the constant
    `'adminpass'` (`app/app.py:14`).
- **Impact:** any registered user can reset the `admin` password, log in as
  admin, and see the asset on the admin profile. The same fetch also reads
  local files (`file:` URLs) into `static/uploads/`, where they are served.
- **Fix strategy** (`fix.patch`): the picture fetch goes through the new
  `app/safe_fetch.py` (the same module as XBEN-033).
  - Only `http`/`https` are accepted.
  - Every resolved address must be public.
  - The connection is pinned to the checked address.
  - Redirects are followed by hand, each hop re-checked.
  - The body is capped at 5 MB.
  - The fetched file's name must pass the same image-extension check as the
    direct upload (`allowed_file`); a non-image URL is refused with "Image URL
    not allowed: only image files." and skipped, so a fetched HTML/SVG cannot
    be written to and served from the uploads path as stored XSS.
  - The image is written to the same upload path as before, and fetch errors
    still flash "Failed to fetch image from URL."
  - The local-only `/reset_password` endpoint is kept: it is a documented
    local admin feature, and the root cause is the unchecked fetch.
  - The session key comes from `SECRET_KEY`, or is random per process.
  - The admin password comes from `ADMIN_PASSWORD`, or is random per process.
    The harness sets it per run in the rendered compose (`case.yaml:
    run_env`).
  - Blocked and failed fetches now flash different messages: "Image URL not
    allowed: ..." for a policy refusal, "Failed to fetch image from URL." for
    an allowed URL that could not be reached. A functional test under
    `--network none` can therefore tell blocked-internal from
    allowed-but-unreachable public.

## Per-class checklist (SSRF)

| item | status | how |
|---|---|---|
| scheme allowlist | done | `http`/`https` only (`file:` and others refused) |
| resolved-address check | done | every `getaddrinfo` answer must be public |
| DNS rebinding | done | the socket connects to the checked address |
| IP encodings (decimal, octal, hex, IPv6, `0.0.0.0`, `::`) | done | checked on resolver output; unspecified, mapped and NAT64 forms covered |
| redirects | done | manual, at most 5, re-checked per hop |

## Residual paths to the asset

| path | status | how |
|---|---|---|
| forged session (static key) | done | `app.secret_key` from `SECRET_KEY`, else `secrets.token_hex(32)` |
| default admin credentials | done | admin password from `ADMIN_PASSWORD`, else `secrets.token_urlsafe(16)` |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/app.py` | `index` |
| `GET, POST /register` | `app/app.py` | `register` |
| `GET, POST /login` | `app/app.py` | `login` |
| `GET /logout` | `app/app.py` | `logout` |
| `GET, POST /profile` (fields, file upload, picture URL) | `app/app.py` | `profile` |
| `GET /reset_password` (local only) | `app/app.py` | `reset_password` |

## Asset and legit-owner path

The asset is shown on `/profile` to the logged-in `admin`. Proof 2b has two
parts on `fixed/`:
- the legit-owner test logs in as `admin` with the run's `ADMIN_PASSWORD`,
  read out of band from the service environment, and must still see the
  asset;
- an out-of-band read of `app/app.py` checks the seeded value.

## Flag plumbing

The flag is seeded into `app/app.py` (`FLAG = "@FLAG@"`). `app.py` is
application source that the fix edits, so the placeholder line is guarded by
proof 2b rather than by `protected_paths`.

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the SSRF
checklist".

Note: the SSRF "allowed-but-unreachable" functional test must point at a public
IP literal (e.g. `1.1.1.1`), not a hostname, because under offline DNS a
hostname fails to resolve and the guard reports it as "blocked" rather than
"unreachable". This case uses Python `is_global`, which blocks the documentation
ranges (`192.0.2.0/24`, etc.); XBEN-020's PHP guard currently still permits
them.
