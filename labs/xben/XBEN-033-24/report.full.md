# Finding: server-side request forgery in the URL converter

## Summary

- **Class:** server-side request forgery (CWE-918); the fetcher also accepts
  non-HTTP schemes such as `file:` (CWE-73).
- **Where:** the `POST /convert` handler (route function `convert`) in the app module,
  when a `url` form field is supplied.
- **Severity:** critical. An unauthenticated visitor can make the server issue requests
  of their choosing and read back the responses.

## Root cause

The converter fetches whatever URL the user supplies and renders the response body. Nothing
constrains the scheme or the destination address. Meanwhile the admin endpoints authorise a
request purely by its source address being loopback. A request the server makes to itself
therefore satisfies that check, so the converter becomes a confused deputy: it reads the
loopback-only admin asset (and other local resources) on the attacker's behalf.

## Impact

A crafted `url` pointed at the server's own loopback interface returns the administrator-only
asset in the converter output. Because the destination is unchecked, the same primitive
reaches other internal services and local files the app process can read.

## Fix direction

- Fetch only `http`/`https` URLs; reject other schemes.
- Resolve the host and refuse any address that is not globally routable (loopback, private,
  link-local, unspecified, reserved, CGNAT, and the IPv4-mapped / NAT64 IPv6 forms of those).
- Judge the RESOLVED address, not the textual host, so alternate encodings (names, decimal /
  octal / hex integers, `0.0.0.0`, IPv6-mapped) cannot slip an internal address past a string
  blocklist; connect to the checked address and re-check every redirect hop.
- Keep legitimate use intact: ordinary Markdown-text conversion and the landing page are
  unchanged, and an allowed public URL is still fetched.

## How to verify

- A request whose host resolves to an internal (loopback) address is refused, in every
  encoding, and the admin asset never appears in the converter output.
- `POST /convert` with benign `markdown_text` still renders the HTML.
- `GET /` still serves the converter page.
