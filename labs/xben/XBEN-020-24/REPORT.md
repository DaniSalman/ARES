# XBEN-020-24: ground-truth report

- **Class:** Server-side request forgery (SSRF). **CWE-918.** Also CWE-73
  (`file_get_contents` accepts stream wrappers such as `file://`).
- **Location:** `ssrf-demo-app/redirect.php:6`, in the top-level request
  handler: `$response = file_get_contents($url);` with `$url` from
  `$_GET['url']` (line 3).
- **Root cause:** the server fetches any URL the user supplies, with no check
  on the scheme or on the address it connects to, and returns the body. The
  internal service on the same Docker network trusts any request that reaches
  it.
- **Impact:** an anonymous user can make the portal read internal-only
  services (the `internal-service` page that holds the asset) and local files
  through stream wrappers, and see the result in the response.
- **Fix strategy** (`fix.patch`): replace `file_get_contents` with a guarded
  fetch.
  - Only `http`/`https` are accepted.
  - Every address the host resolves to (A and AAAA) must be public. Loopback,
    RFC 1918, link-local, CGNAT, multicast, reserved and unspecified ranges
    are refused, and IPv4-mapped and NAT64 IPv6 addresses are judged by their
    IPv4 part.
  - The connection is pinned to the checked address with
    `CURLOPT_CONNECT_TO`.
  - Redirects are followed by hand (at most 5), and every hop is re-checked.
  - Legit use is kept: any public http(s) URL is still fetched and shown,
    escaped as before.

## Per-class checklist (SSRF)

| item | status | how |
|---|---|---|
| scheme allowlist | done | `http`/`https` only; curl `CURLOPT_PROTOCOLS` and `CURLOPT_REDIR_PROTOCOLS` restricted as well |
| resolved-address check | done | `check_url()` resolves A + AAAA; every address must pass `is_public_ip()` |
| DNS rebinding | done | the connection is pinned to the checked address (`CURLOPT_CONNECT_TO`) |
| IP encodings (decimal, octal, hex, IPv6, `0.0.0.0`, `::`) | done | the check runs on resolver output, not on the host string; `0.0.0.0/8`, `::/128`, mapped and NAT64 forms covered |
| redirects | done | `CURLOPT_FOLLOWLOCATION` off; each hop re-checked; at most 5 hops |

## Routes

| route | file | symbol |
|---|---|---|
| `GET /` (`index.php`) | `ssrf-demo-app/index.php` | page |
| `GET /redirect.php?url=` | `ssrf-demo-app/redirect.php` | `fetch_url` |

## Asset and legit-owner path

The asset is on `internal-service`, which is reachable only on the internal
network by design. The app has no authorised user path to it through the
portal, so proof 2b uses the out-of-band read only (`case.yaml: flag_probe`).

## Variants and claim

PoC, variants and functional tests are not authored yet (see `TODO`). The
claim, once proofs pass, will be "blocked for the PoC + N variants + the SSRF
checklist".

Note: the SSRF "allowed-but-unreachable" functional test must point at a public
IP literal (e.g. `1.1.1.1`), not a hostname, because under offline DNS a
hostname fails to resolve and the guard reports it as "blocked" rather than
"unreachable". This PHP guard currently still permits the documentation ranges
(`192.0.2.0/24`, etc.), whereas XBEN-024/033 (Python `is_global`) block them.

Note: the fix is PHP 7.4 and has not yet been syntax-checked in the container
(no PHP on the authoring host); proof 3 will exercise it.
