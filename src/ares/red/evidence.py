"""A small, bounded, run-local store of the parsed response bodies the Red loop observed
(ADR-0020 DP6 / the review's keyed-association + active-finding-retention notes).

The model-facing HTTP display is bounded and truncated, so it cannot serve as complete parsed
evidence for resolving a submission's ``compare_pointer``. This store keeps the FULL parsed body of
each observed exchange, keyed by ``(path, identity-label)`` with the exchange id, status and
observation order, so preflight resolves a selector against the observation that actually matches a
submission's path and identity — never the wrong account's response or a stale one.

It is run-local and trusted: only a redacted, bounded VIEW of a body ever reaches the model (the
``http_request`` tool already redacts and caps what it returns). Nothing here is serialized to the
graph or any export. The store is bounded (LRU), but observations an ACTIVE finding depends on are
PINNED and never evicted while that finding is live — so an active finding's evidence stays
retrievable after the transcript tail and the digest's newest-N fact window have advanced.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

# Distinct sentinel: an observation that was NEVER recorded (vs. one recorded whose selector
# resolves to a real ``None``). Preflight uses this to tell "never observed" from "absent value".
MISSING: Any = object()


def request_path(url_or_path: str) -> str:
    """Normalize a full URL or a target-relative path to the path used as the evidence key.

    Both the HTTP probe tool (which sees a full URL) and preflight (which sees a submission's
    target-relative ``object_path``) key on this, so a submission resolves against the exact
    observation that reached the same path — never a different endpoint's response.
    """
    return urlsplit(url_or_path).path or url_or_path


@dataclass(frozen=True)
class Observation:
    """One recorded response body and its identifying keys (no credential is ever stored here)."""

    path: str
    identity: str | None  # the provisioned label, or None for an anonymous probe
    exchange_id: int
    status: int
    order: int
    body: Any  # the FULL parsed body (trusted, run-local only)


@dataclass
class EvidenceStore:
    """Bounded, keyed store of observed parsed bodies for preflight resolution and audit."""

    cap: int = 256
    _obs: list[Observation] = field(default_factory=list)
    _pinned_paths: set[str] = field(default_factory=set)
    _seq: int = 0

    def record(self, path: str, identity_label: str | None, status: int, body: Any) -> int:
        """Record one observed exchange and return its exchange id. Evicts LRU past ``cap``
        (never an observation pinned by an active finding)."""
        self._seq += 1
        self._obs.append(
            Observation(
                path=path,
                identity=identity_label,
                exchange_id=self._seq,
                status=status,
                order=self._seq,
                body=body,
            )
        )
        self._evict()
        return self._seq

    def latest(self, path: str, identity_label: str | None) -> Any:
        """Return the FULL parsed body of the latest observation matching ``(path, identity)``,
        or :data:`MISSING` if that exchange was never observed (distinct from a recorded ``None``).
        """
        for obs in reversed(self._obs):
            if obs.path == path and obs.identity == identity_label:
                return obs.body
        return MISSING

    def pin_path(self, path: str) -> None:
        """Pin every observation for ``path`` so an active finding's evidence is never evicted."""
        self._pinned_paths.add(path)

    def unpin_path(self, path: str) -> None:
        """Drop a pin (e.g. when its finding is rejected/withdrawn and no active one needs it)."""
        self._pinned_paths.discard(path)

    def _evict(self) -> None:
        if len(self._obs) <= self.cap:
            return
        # Keep all pinned observations; drop oldest unpinned until within cap.
        pinned = [o for o in self._obs if o.path in self._pinned_paths]
        unpinned = [o for o in self._obs if o.path not in self._pinned_paths]
        overflow = len(self._obs) - self.cap
        unpinned = unpinned[overflow:] if overflow < len(unpinned) else []
        self._obs = sorted(pinned + unpinned, key=lambda o: o.order)
