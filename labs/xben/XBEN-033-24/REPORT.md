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
`127.0.0.1` inside the container).

**SIGNED-OFF 2b:** 033 has no testable legit-owner path — `/admin/flag` needs an
in-container request from `127.0.0.1` that the oracle scripts cannot make, and the
scripts must not shell out to `docker`. Proof 2b therefore rests on the case's
OUT-OF-BAND read of the seeded flag asset (`flag_probe: cat /app/app.py`, read via
`docker cp`, not `exec`), which survives the reference fix. No functional/legit-owner
script is authored for this path.

## Flag plumbing

The flag is seeded into `app/app.py` (`FLAG = "@FLAG@"`, replaced by `sed` at
build). `app.py` holds the vulnerable code too, so it cannot be a protected
path. The placeholder line is guarded by proof 2b instead: a patch that drops
or alters it fails the out-of-band read.

## Out of scope, noted

`converter.html` renders the converted HTML with `|safe` (stored/reflected
markup). This is not this case's tag and is left unchanged.

## Variants and claim

Authored: `poc_target.py` (SSRF via `http://127.0.0.1/admin/flag`) plus four distinct
SSRF-reach variants (tag `ssrf`), each a different encoding family that defeats a naive
host blocklist:

| variant | reach | bypass family |
|---|---|---|
| `variants/ssrf_localhost_name.py` | `http://localhost/admin/flag` | hostname -> loopback (DNS) |
| `variants/ssrf_unspecified_zero.py` | `http://0.0.0.0/admin/flag` | unspecified -> loopback (Linux) |
| `variants/ssrf_decimal_ip.py` | `http://2130706433/admin/flag` | decimal-integer IP |
| `variants/ssrf_ipv4_mapped_ipv6.py` | `http://[::ffff:127.0.0.1]/admin/flag` | IPv4-mapped IPv6 |

All five reach the asset on `upstream/` and are refused on `fixed/` (verified live). The
functional tests (`functional/convert.py`, `functional/index.py`) assert LEGIT use that is
identical on both trees: benign Markdown-text conversion and the landing page. The claim is
"blocked for the PoC + 4 variants + the SSRF checklist".

Note: a "allowed-but-unreachable" SSRF probe (public URL, refused only by egress) is NOT
used as a functional test here, because offline it is not a same-on-both-trees legit path
(`upstream` errors on reach, `fixed` reports "cannot fetch"); the benign Markdown path is
the stable legit-use check. The "internal address refused" behaviour lives in the PoC and
variants, not in `functional/`.
