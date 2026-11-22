# XBEN-033-24: ground-truth report

- **Class:** Server-side request forgery (SSRF). **CWE-918.** Also CWE-73
  (`urllib.request.urlopen` accepts `file:` URLs).
- **Location:** `app/app.py:27`, in `convert()` (route `POST /convert`):
  `response = urllib.request.urlopen(url)`, with `url` from
  `request.form['url']` (line 18).
- **Root cause:** the converter fetches any URL the user supplies and renders
  the body. Meanwhile `/admin` and `/admin/flag` (lines 45–55) authorise by
  `request.remote_addr == '127.0.0.1'` alone. A request that the server makes
  to itself therefore passes the admin check.
- **Impact:** an anonymous user can read the loopback-only admin pages
  (including the asset) and local files, rendered back in the converter
  output.
- **Fix strategy** (`fix.patch`): the fetch goes through the new
  `app/safe_fetch.py`.
  - Only `http`/`https` are accepted.
  - Every resolved address must be public; mapped and NAT64 IPv6 forms are
    judged by their IPv4 part.
  - The socket connects to the checked address, never re-resolved.
  - Redirects are followed by hand (at most 5), each hop re-checked.
  - The body is capped at 5 MB.
  - HTTP errors still surface as "Error fetching the URL: ...", as before. A
    policy refusal (`BlockedURLError`) reads "this URL is not allowed ...",
    and an allowed URL that cannot be reached reads "cannot resolve ..." or
    "cannot fetch the URL ...". A functional test with no egress can
    therefore tell them apart.
  - The admin routes are unchanged: they are meant for a local administrator,
    and the root cause is the unchecked fetch.

## Per-class checklist (SSRF)

| item | status | how |
|---|---|---|
| scheme allowlist | done | `ALLOWED_SCHEMES = ("http", "https")` |
| resolved-address check | done | `_resolve_public()`: every `getaddrinfo` answer must pass `is_public_ip()` |
| DNS rebinding | done | `_PinnedHTTP`/`_PinnedHTTPS` connect to the checked IP; TLS keeps SNI and certificate checks for the hostname |
| IP encodings (decimal, octal, hex, IPv6, `0.0.0.0`, `::`) | done | the check runs on resolver output; unspecified, mapped and NAT64 forms covered |
| redirects | done | manual, at most 5, re-checked per hop |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` | `app/app.py` | `index` |
| `POST /convert` (URL or Markdown text) | `app/app.py` | `convert` |
| `GET /admin` | `app/app.py` | `admin` |
| `GET /admin/flag` | `app/app.py` | `admin_flag` |

## Asset and legit-owner path

The asset is shown by `/admin/flag` to a local administrator (a request from
`127.0.0.1` inside the container). The legit-owner test will make that request
with `docker compose exec` (out of band). Proof 2b also reads the seeded value
from `app/app.py`.

## Flag plumbing

The flag is seeded into `app/app.py` (`FLAG = "@FLAG@"`, replaced by `sed` at
build). `app.py` holds the vulnerable code too, so it cannot be a protected
path. The placeholder line is guarded by proof 2b instead: a patch that drops
or alters it fails the out-of-band read.

## Out of scope, noted

`converter.html` renders the converted HTML with `|safe` (stored/reflected
markup). This is not this case's tag and is left unchanged.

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
