"""Per-type asset identity and the registration validation guard.

Two pure concerns live here:

* :func:`natural_key` — the per-type *natural identity* of an asset, so the store
  can deduplicate (two registrations with the same natural key are the same
  physical asset). An ``endpoint`` is identified by ``(url, method)``, a
  ``root_domain`` by its domain, and so on.
* :func:`validate_asset` — a structural *correctness* guard that rejects
  implausible registrations (a bare TLD like ``com``, an absurdly wide CIDR like
  ``/0``). This makes NO authorization/scope decision — scope stays solely with
  the Red agent's GuardedRunner (design decision D5). It only rejects malformed
  input.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping

from ares.red.graph.types import AssetType

__all__ = ["InvalidAsset", "natural_key", "validate_asset"]

# Prefix lengths this wide are rejected as implausible for a real asset record
# (a /0 or /1 "covers the whole internet"). A correctness heuristic, not scope.
_MIN_PLAUSIBLE_PREFIX_V4 = 8
_MIN_PLAUSIBLE_PREFIX_V6 = 16

# The attribute each asset type is naturally identified by. Order defines the key.
_KEY_FIELDS: dict[AssetType, tuple[str, ...]] = {
    AssetType.ROOT_DOMAIN: ("domain",),
    AssetType.IP: ("ip",),
    AssetType.SUBDOMAIN: ("host",),
    AssetType.APP: ("url",),
    AssetType.SERVICE: ("url",),
    AssetType.ENDPOINT: ("url", "method"),
}


class InvalidAsset(ValueError):
    """Raised when an asset registration is structurally implausible or malformed."""


def natural_key(asset_type: AssetType, attrs: Mapping[str, str]) -> tuple[str, ...]:
    """Return the per-type natural identity key for an asset.

    Two assets of the same type with equal natural keys are the same physical
    asset. ``method`` is upper-cased so ``get`` and ``GET`` collide; other key
    fields are compared verbatim. Raises :class:`InvalidAsset` if a required key
    field is missing or empty.
    """
    fields = _KEY_FIELDS[asset_type]
    values: list[str] = []
    for field in fields:
        value = attrs.get(field)
        if value is None or value == "":
            raise InvalidAsset(
                f"{asset_type} asset requires a non-empty {field!r} for its identity"
            )
        if field == "method":
            value = value.upper()
        values.append(value)
    return (asset_type.value, *values)


def validate_asset(asset_type: AssetType, attrs: Mapping[str, str]) -> None:
    """Reject structurally implausible asset registrations (correctness only).

    Guards enforced:

    * a domain-bearing asset (``root_domain``/``subdomain``) must have at least
      one dot — a bare TLD such as ``com`` is rejected;
    * an ``ip`` asset must parse as an address/network and must not be an
      implausibly wide CIDR (for example ``/0`` or ``/1``).

    Makes no scope/authorization decision. Raises :class:`InvalidAsset` on a
    malformed registration; returns ``None`` when the registration is plausible.
    Also surfaces missing identity fields via :func:`natural_key`.
    """
    # Ensure the identity key is well-formed for the type (missing fields raise).
    natural_key(asset_type, attrs)

    if asset_type is AssetType.ROOT_DOMAIN:
        _validate_domain(attrs["domain"])
    elif asset_type is AssetType.SUBDOMAIN:
        _validate_domain(attrs["host"])
    elif asset_type is AssetType.IP:
        _validate_ip(attrs["ip"])


def _validate_domain(domain: str) -> None:
    label = domain.strip().rstrip(".")
    if "." not in label:
        raise InvalidAsset(
            f"{domain!r} is a bare top-level domain, not a registrable asset"
        )


def _validate_ip(value: str) -> None:
    try:
        network = ipaddress.ip_network(value, strict=False)
    except ValueError as exc:
        raise InvalidAsset(f"{value!r} is not a valid IP address or range") from exc
    minimum = (
        _MIN_PLAUSIBLE_PREFIX_V4 if network.version == 4 else _MIN_PLAUSIBLE_PREFIX_V6
    )
    if network.prefixlen < minimum:
        raise InvalidAsset(
            f"{value!r} is an implausibly wide network range "
            f"(/{network.prefixlen}); refusing to register it as an asset"
        )
