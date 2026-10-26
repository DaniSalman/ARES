"""The scope guard — the single chokepoint before any target access.

Every outbound request and every external-tool invocation resolves its target
host through :meth:`ScopeGuard.check`, which raises :class:`ScopeError` if the
host is not on the allowlist. This is default-deny and runs before the model, the
command, or the socket — a confused or prompt-injected model cannot talk its way
past it.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from ares.scope.allowlist import Allowlist, load_allowlist


class ScopeError(Exception):
    """Raised when a target host is outside the authorized allowlist."""


def extract_host(target: str) -> str:
    """Pull the bare host out of a URL or a ``host[:port]`` string.

    Raises ``ScopeError`` if no host can be determined — we refuse the ambiguous
    case rather than guessing.
    """
    target = target.strip()
    if not target:
        raise ScopeError("empty target")

    # Full URL (has a scheme like http://).
    if "://" in target:
        host = urlsplit(target).hostname
        if not host:
            raise ScopeError(f"could not parse host from URL: {target!r}")
        return host

    # Bracketed IPv6 literal, optionally with a port: [::1]:3000
    if target.startswith("["):
        end = target.find("]")
        if end == -1:
            raise ScopeError(f"malformed IPv6 target: {target!r}")
        return target[1:end]

    # Bare IPv6 literal without brackets (has 2+ colons).
    if target.count(":") >= 2:
        return target

    # host or host:port
    return target.split(":", 1)[0]


class ScopeGuard:
    """Guards all target access against an :class:`Allowlist`."""

    def __init__(self, allowlist: Allowlist | None = None) -> None:
        self.allowlist = allowlist or load_allowlist()

    def is_allowed(self, target: str) -> bool:
        try:
            self.check(target)
            return True
        except ScopeError:
            return False

    def check(self, target: str) -> str:
        """Return the normalized host if allowed; raise :class:`ScopeError` if not.

        An IP literal is allowed only if it is inside an allowed network (or an
        exact listed IP). A hostname is allowed only by exact match — we never
        resolve it to an IP and then allow, to avoid DNS-rebinding bypasses.
        """
        host = extract_host(target)
        normalized = host.lower()

        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None

        if ip is not None:
            if self.allowlist.allows_ip(ip) or self.allowlist.allows_hostname(normalized):
                return normalized
            raise ScopeError(
                f"target IP {host!r} is not in the authorized allowlist "
                f"({self.allowlist.describe()}). Refusing. See docs/RULES_OF_ENGAGEMENT.md."
            )

        if self.allowlist.allows_hostname(normalized):
            return normalized

        raise ScopeError(
            f"target host {host!r} is not in the authorized allowlist "
            f"({self.allowlist.describe()}). Refusing. See docs/RULES_OF_ENGAGEMENT.md."
        )
