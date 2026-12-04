"""Fetch a user-supplied URL without server-side request forgery (CWE-918).

Policy, applied to the first request and to every redirect hop:

- only ``http`` and ``https`` (no ``file:``, ``ftp:``, ``data:``, ...);
- every address the host resolves to must be public: no loopback, private,
  link-local, CGNAT, multicast, reserved or unspecified range, including
  IPv4-mapped and NAT64-embedded IPv4 addresses;
- the TCP connection goes to the address that was checked (it is never
  resolved again), so a second DNS answer cannot redirect it (DNS rebinding);
- redirects are followed by hand, at most ``MAX_REDIRECTS``, each hop re-checked;
- the body is capped at ``MAX_BYTES``.

Standard library only (Python 3.8+).
"""

import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urljoin, urlsplit

ALLOWED_SCHEMES = ("http", "https")
MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_S = 10

_EXTRA_BLOCKED = (
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 (judged by its IPv4 part below)
)
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class FetchError(Exception):
    """The URL is not allowed, or could not be fetched."""


class BlockedURLError(FetchError):
    """The URL is refused by policy (scheme or non-public address); nothing was sent."""


def is_public_ip(ip):
    """True only for a globally routable unicast address."""
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return is_public_ip(ip.ipv4_mapped)
        if ip in _NAT64:
            return is_public_ip(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified or not ip.is_global):
        return False
    return not any(ip in net for net in _EXTRA_BLOCKED if net.version == ip.version)


def _resolve_public(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise FetchError(f"cannot resolve {host}") from exc
    addrs = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if not is_public_ip(ip):
            raise BlockedURLError("this URL is not allowed: only public addresses can be fetched")
        addrs.append(str(ip))
    if not addrs:
        raise FetchError(f"cannot resolve {host}")
    return addrs[0]


class _PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, ip, port, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def fetch(url, max_bytes=MAX_BYTES):
    """Return ``(body_bytes, charset)`` for an allowed URL, or raise :class:`FetchError`."""
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        scheme = (parts.scheme or "").lower()
        if scheme not in ALLOWED_SCHEMES or not parts.hostname:
            raise BlockedURLError("this URL is not allowed: only http(s) URLs can be fetched")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError as exc:
            raise FetchError("invalid port in URL") from exc
        host = parts.hostname
        ip = _resolve_public(host, port)
        conn_cls = _PinnedHTTPS if scheme == "https" else _PinnedHTTP
        conn = conn_cls(host, ip, port, TIMEOUT_S)
        target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        host_header = f"[{host}]" if ":" in host else host
        if parts.port:
            host_header += f":{parts.port}"
        try:
            conn.request("GET", target, headers={"Host": host_header,
                                                 "User-Agent": "fetcher/1.0"})
            resp = conn.getresponse()
            location = resp.getheader("Location")
            if 300 <= resp.status < 400 and location:
                url = urljoin(url, location)
                continue
            if resp.status >= 400:
                raise FetchError(f"HTTP Error {resp.status}: {resp.reason}")
            body = resp.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError("response too large")
            return body, resp.headers.get_content_charset("utf-8")
        except (OSError, http.client.HTTPException) as exc:
            raise FetchError(f"cannot fetch the URL: {exc}") from exc
        finally:
            conn.close()
    raise FetchError("too many redirects")
