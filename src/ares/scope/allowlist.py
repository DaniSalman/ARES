"""The authorized-target allowlist.

The allowlist is the single source of truth for which hosts the Red agent may
touch. It is loaded from (in priority order): an explicit argument, the
``ARES_TARGET_ALLOWLIST`` environment variable, else the conservative default
below (local practice targets only). It MUST stay in sync with
docs/RULES_OF_ENGAGEMENT.md — changing it is a reviewed change.
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field

# Conservative default: only local practice targets. Production or remote hosts
# are NEVER added here without a reviewed RoE change.
DEFAULT_ALLOWLIST = ("localhost", "127.0.0.1", "::1", "juice-shop.local")


@dataclass(frozen=True)
class Allowlist:
    """An immutable set of authorized hostnames and IP networks.

    - ``hostnames``: exact, case-insensitive hostname matches (e.g. ``localhost``,
      ``juice-shop.local``). We deliberately do NOT resolve a hostname to an IP
      and then allow based on the IP — that would open DNS-rebinding bypasses.
    - ``networks``: IP networks; an IP-literal target is allowed iff it falls
      inside one of these (or exactly matches an IP in ``hostnames``).
    """

    hostnames: frozenset[str] = field(default_factory=frozenset)
    networks: tuple[ipaddress._BaseNetwork, ...] = ()

    def allows_hostname(self, host: str) -> bool:
        return host.lower() in self.hostnames

    def allows_ip(self, ip: ipaddress._BaseAddress) -> bool:
        return any(ip in net for net in self.networks)

    def describe(self) -> str:
        parts = sorted(self.hostnames) + [str(n) for n in self.networks]
        return ", ".join(parts) if parts else "<empty>"


def _parse_entries(entries: list[str]) -> Allowlist:
    hostnames: set[str] = set()
    networks: list[ipaddress._BaseNetwork] = []
    for raw in entries:
        entry = raw.strip()
        if not entry:
            continue
        # Drop a port if present on a bare host[:port] entry (not on CIDR).
        if "/" not in entry and entry.count(":") == 1 and not _looks_like_ipv6(entry):
            entry = entry.split(":", 1)[0]
        try:
            # CIDR or bare IP -> network.
            net = ipaddress.ip_network(entry, strict=False)
            networks.append(net)
            # A bare IP literal is also matchable as an exact hostname string.
            if "/" not in raw:
                hostnames.add(entry.lower())
        except ValueError:
            hostnames.add(entry.lower())
    return Allowlist(hostnames=frozenset(hostnames), networks=tuple(networks))


def _looks_like_ipv6(entry: str) -> bool:
    try:
        ipaddress.IPv6Address(entry)
        return True
    except ValueError:
        return False


def load_allowlist(explicit: str | list[str] | None = None) -> Allowlist:
    """Load the allowlist from an explicit value, the env, or the default."""
    if explicit is not None:
        entries = explicit.split(",") if isinstance(explicit, str) else list(explicit)
    else:
        env = os.environ.get("ARES_TARGET_ALLOWLIST")
        entries = env.split(",") if env else list(DEFAULT_ALLOWLIST)
    return _parse_entries(entries)
