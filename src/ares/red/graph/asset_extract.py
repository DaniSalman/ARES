"""Turn URL references in a command into typed asset registrations (ADR-0016 / DP1-A).

Pure and side-effect-free: given the ``command`` a probe ran (plus the run's
``target`` and, optionally, the ``observation``), return the referenced assets —
the ``endpoint`` keyed on ``(url, method)``, the enclosing ``service``
(origin), and the ``subdomain``/``root_domain`` or ``ip`` of its host. The command
string identifies possible assets. It carries no proof of endpoint contact.

This module makes NO network request and NO authorization decision — it only parses
strings. Malformed or unrecognized input yields an empty list (never a wrong or
duplicate registration); the caller (``_GraphRecorder``) registers whatever comes
back and swallows any downstream error (ADR-0016 / DP3). Uses only the stdlib.
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ares.red.graph.identity import InvalidAsset, natural_key
from ares.red.graph.types import AssetType

__all__ = ["AssetRegistration", "extract_assets", "extract_from_url"]

# A URL run in a shell command. Excludes whitespace, quotes and shell metacharacters
# so a trailing quote/brace/pipe does not get swallowed into the URL.
_URL_RE = re.compile(r"""https?://[^\s'"<>()\[\]{}|\\^`]+""", re.IGNORECASE)
# curl method flags: ``-X POST`` / ``-XPOST`` / ``--request POST`` / ``--request=POST``.
_METHOD_RE = re.compile(r"(?:-X\s*|--request[=\s]+)([A-Za-z]+)")
# curl flags that imply a POST body when no explicit method is given.
_BODY_RE = re.compile(r"(?:^|\s)(?:-d|--data(?:-raw|-binary|-urlencode)?|--json)\b")
# An HTTP status line in the observation (``curl -i``), used only to enrich attrs.
_STATUS_RE = re.compile(r"HTTP/\d(?:\.\d)?\s+(\d{3})")


@dataclass(frozen=True)
class AssetRegistration:
    """One asset to register: its type and the attributes to upsert."""

    asset_type: AssetType
    attrs: dict[str, str] = field(default_factory=dict)


def _find_urls(text: str) -> list[str]:
    return [m.rstrip(".,;") for m in _URL_RE.findall(text or "")]


def _method(command: str) -> str:
    m = _METHOD_RE.search(command or "")
    if m:
        return m.group(1).upper()
    return "POST" if _BODY_RE.search(command or "") else "GET"


def _as_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _registrable(host: str) -> str | None:
    labels = [p for p in host.split(".") if p]
    return ".".join(labels[-2:]) if len(labels) >= 2 else None


def _assets_for_url(
    url: str, method: str, status: str | None, *, include_endpoint: bool
) -> list[AssetRegistration]:
    try:
        sp = urlsplit(url)
    except ValueError:
        return []
    if sp.scheme.lower() not in ("http", "https") or not sp.hostname:
        return []
    host = sp.hostname.lower()
    origin = f"{sp.scheme.lower()}://{host}" + (f":{sp.port}" if sp.port else "")

    out: list[AssetRegistration] = []
    if include_endpoint:
        attrs: dict[str, str] = {"url": origin + (sp.path or "/"), "method": method}
        # The path and method identify the endpoint. Query values can contain credentials.
        if status:
            attrs["status"] = status
        out.append(AssetRegistration(AssetType.ENDPOINT, attrs))
    out.append(AssetRegistration(AssetType.SERVICE, {"url": origin}))

    if _as_ip(host):
        out.append(AssetRegistration(AssetType.IP, {"ip": host}))
    elif "." in host:
        out.append(AssetRegistration(AssetType.SUBDOMAIN, {"host": host}))
        registrable = _registrable(host)
        if registrable:
            out.append(AssetRegistration(AssetType.ROOT_DOMAIN, {"domain": registrable}))
    return out


def extract_assets(
    command: str, target: str | None = None, observation: str | None = None
) -> list[AssetRegistration]:
    """Return the deduplicated assets a command references.

    Endpoints come ONLY from the URLs named in ``command`` — each also yields its
    service/host/domain. ``target`` is folded in at service/host/domain granularity so the
    run's origin is in the world model, but it NEVER yields an endpoint: a command that
    contacted no URL must not register (and mark "tested") an endpoint it never reached
    (QA finding #3b). ``observation`` is read only to enrich an endpoint with its HTTP
    status when cheaply available. Never raises: anything that does not parse is skipped.
    """
    method = _method(command or "")
    status_match = _STATUS_RE.search(observation or "")
    status = status_match.group(1) if status_match else None

    regs: list[AssetRegistration] = []
    for u in _find_urls(command or ""):
        regs.extend(_assets_for_url(u, method, status, include_endpoint=True))
    if target:
        # The target gives service/host/domain context only — never a (fabricated) endpoint.
        regs.extend(_assets_for_url(target, method, None, include_endpoint=False))

    return _dedup(regs)


def extract_from_url(
    url: str, method: str = "GET", status: str | None = None
) -> list[AssetRegistration]:
    """Assets for a single endpoint we actually *exchanged* with (ADR-0018, Tier 2).

    Unlike :func:`extract_assets`, the URL here is known to have been reached, so the endpoint
    is always included: the ``endpoint`` keyed on ``(url, method)`` plus its service/host/domain.
    Credentials in userinfo/query are dropped (the stored URL is ``scheme://host[:port]/path``).
    Never raises; deduplicated on each registration's natural key.
    """
    return _dedup(_assets_for_url(url, method.upper(), status, include_endpoint=True))


def _dedup(regs: list[AssetRegistration]) -> list[AssetRegistration]:
    seen: set[tuple[str, ...]] = set()
    unique: list[AssetRegistration] = []
    for reg in regs:
        try:
            key = natural_key(reg.asset_type, reg.attrs)
        except InvalidAsset:
            continue
        if key in seen:
            continue
        seen.add(key)
        unique.append(reg)
    return unique
