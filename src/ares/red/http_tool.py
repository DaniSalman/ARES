"""Scope-guarded HTTP exchange for the Red loop (ADR-0018, red-contact-evidence).

The confirmer already owns a scope-checked ``httpx`` call (``confirm._http_get_json``). This
generalizes it into a method-aware :func:`http_exchange` that the typed ``http_request`` tool
and the recorder build on, so there is ONE scope-checked HTTP implementation. The identity's
credential is attached here and never surfaced to the model. A recorded :class:`Exchange` is the
Tier-2 evidence that an endpoint was actually *reached* (as opposed to merely mentioned in a
shell command).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ares.scope import ScopeGuard

_BODY_CAP = 2000
# Read-only methods are permitted by default (RoE §4: no destructive actions on shared targets);
# a write method requires an explicit opt-in (only for a resettable/owned target, per engagement).
_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class Exchange:
    """A recorded request/response with an endpoint — Tier-2 evidence of contact."""

    method: str
    url: str
    status: int
    reason: str
    body: str
    ok: bool
    # The FULL parsed response body (JSON when parseable, else the full text), run-local only
    # and NEVER shown to the model — the display ``body`` above is bounded/truncated, so this is
    # what the evidence store resolves a submission's ``compare_pointer`` against (ADR-0020 DP6).
    parsed: Any = None

    def summary(self) -> str:
        """A compact, model-facing view of the exchange (no raw credential)."""
        return f"[{self.status} {self.reason}] {self.method} {self.url}\n{self.body}"


def http_exchange(
    method: str,
    url: str,
    identity: Any = None,
    *,
    guard: ScopeGuard | None = None,
    transport: Any = None,
    timeout: float = 15.0,
    body_cap: int = _BODY_CAP,
    allow_writes: bool = False,
) -> Exchange:
    """Perform one scope-checked HTTP request and return a bounded, structured :class:`Exchange`.

    ``guard.check(url)`` runs BEFORE any socket opens (raises ``ScopeError`` when out of scope),
    exactly like the confirmer. Only read methods (GET/HEAD/OPTIONS) are allowed unless
    ``allow_writes`` is set (RoE §4) — a write method otherwise raises ``ValueError`` before any
    I/O. When ``identity`` is given its credential header is attached — the model supplies only a
    *label*, never the token. ``transport`` lets tests inject an ``httpx.MockTransport``.
    """
    import httpx

    guard = guard or ScopeGuard()
    guard.check(url)  # scope gate, before any I/O
    verb = method.upper()
    if verb not in _READ_METHODS and not allow_writes:
        raise ValueError(
            f"write method {verb!r} is not permitted (RoE §4: no destructive actions); "
            "use a read method (GET/HEAD/OPTIONS)"
        )
    headers: dict[str, str] = {}
    if identity is not None:
        headers[identity.header_name] = identity.header_value

    client_kwargs: dict[str, Any] = {"timeout": timeout}
    if transport is not None:
        client_kwargs["transport"] = transport
    with httpx.Client(**client_kwargs) as client:
        resp = client.request(verb, url, headers=headers)

    try:
        parsed: Any = resp.json()
    except ValueError:
        parsed = resp.text
    body = resp.text
    if len(body) > body_cap:
        body = body[:body_cap] + " …(truncated)"
    return Exchange(
        method=verb,
        url=url,
        status=resp.status_code,
        reason=resp.reason_phrase or "",
        body=body,
        ok=resp.is_success,
        parsed=parsed,
    )
