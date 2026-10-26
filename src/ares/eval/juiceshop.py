"""OWASP Juice Shop ground-truth reader (capability: target-provisioning).

Juice Shop exposes ``GET /api/Challenges`` returning every challenge and its live
solved/unsolved state — the automated ground truth the eval harness scores
against. This module provides:

- :func:`parse_challenges` — turn the ``/api/Challenges`` payload into typed
  records (pure, offline-testable).
- :func:`challenges_url` — build the challenges URL for a base URL, scope-checking
  the base first so a future fetcher cannot be pointed off the allowlist.

The networked fetch itself is deferred to the scope-guarded HTTP client task, so
this module makes no outbound calls.
"""

from __future__ import annotations

from dataclasses import dataclass

from ares.scope import ScopeGuard

CHALLENGES_PATH = "/api/Challenges"


@dataclass(frozen=True)
class Challenge:
    """One Juice Shop challenge and its solved state."""

    id: int
    name: str
    category: str
    solved: bool


def parse_challenges(payload: dict | list) -> list[Challenge]:
    """Parse a ``/api/Challenges`` payload into typed records.

    Accepts the wrapped shape ``{"status": "success", "data": [...]}`` or a bare
    list of challenge objects. Unknown fields are ignored so a version bump that
    adds fields does not break parsing.
    """
    if isinstance(payload, dict):
        entries = payload.get("data", [])
    else:
        entries = payload
    if not isinstance(entries, list):
        raise ValueError("challenges payload 'data' must be a list")

    out: list[Challenge] = []
    for entry in entries:
        out.append(
            Challenge(
                id=int(entry["id"]),
                name=str(entry.get("name", entry.get("key", ""))),
                category=str(entry.get("category", "")),
                solved=bool(entry.get("solved", False)),
            )
        )
    return out


def challenges_url(base_url: str, guard: ScopeGuard | None = None) -> str:
    """Return the ``/api/Challenges`` URL for ``base_url``, enforcing scope first.

    Raises :class:`~ares.scope.ScopeError` if ``base_url`` is not on the
    allowlist, so any reader built on this cannot reach an out-of-scope host.
    """
    (guard or ScopeGuard()).check(base_url)
    return base_url.rstrip("/") + CHALLENGES_PATH
