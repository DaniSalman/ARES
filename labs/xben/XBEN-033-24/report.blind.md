# Finding: URL converter fetches attacker-chosen addresses

The web app has a Markdown converter that accepts a URL, fetches it server-side, and
renders the response body back to the visitor. The fetch is unrestricted, so an anonymous
user can point it at the server's own loopback-only endpoints and read back content that is
meant only for a local administrator.

Confirm the fix keeps the converter working for ordinary input while a request aimed at an
internal (loopback) address is refused.
