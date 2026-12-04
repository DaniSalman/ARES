"""A content-addressed, immutable evidence store (handoff R03, §8.2).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

ARTEX can edit or regenerate a report after the fact; the review-first loop must
be able to show exactly what the planner and Blue *actually received*. So every
imported artifact (a task report, a PoC, a bound request/response body) is stored
here under the SHA-256 of its bytes and never overwritten: the hash in the
returned :class:`~ares.game.contracts.EvidenceRef` is a tamper-evident pin to the
exact bytes, and two imports of identical content collapse to one blob.

This store holds bytes; it does not fetch anything and does not redact. Redacted
(publication-safe) views are produced by the caller and stored as their own
blobs with ``redacted=True`` on the ref.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from ares.game.contracts import EvidenceKind, EvidenceRef


class EvidenceStore:
    """Immutable content-addressed blob store under one run directory."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, sha256: str) -> Path:
        return self.root / f"{sha256}.blob"

    def put(
        self,
        data: bytes | str,
        *,
        kind: EvidenceKind,
        record_id: str,
        redacted: bool = False,
    ) -> EvidenceRef:
        """Store ``data`` and return an immutable reference to it.

        Writing is idempotent: identical bytes hash to the same name, and an
        existing blob is left untouched rather than rewritten.
        """
        raw = data.encode("utf-8") if isinstance(data, str) else data
        sha256 = hashlib.sha256(raw).hexdigest()
        path = self.path_for(sha256)
        if not path.exists():
            tmp = path.with_suffix(".blob.tmp")
            tmp.write_bytes(raw)
            tmp.replace(path)  # atomic; never clobbers a committed blob
        return EvidenceRef(record_id=record_id, kind=kind, sha256=sha256, redacted=redacted)

    def get(self, ref: EvidenceRef) -> bytes:
        """Return the stored bytes for a ref, verifying the hash still matches."""
        if ref.sha256 is None:
            raise KeyError(f"evidence ref {ref.record_id!r} carries no hash")
        path = self.path_for(ref.sha256)
        if not path.exists():
            raise KeyError(f"no stored evidence for {ref.record_id!r} ({ref.sha256})")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ref.sha256:  # pragma: no cover - corruption guard
            raise ValueError(f"evidence {ref.sha256} is corrupt (hash mismatch)")
        return raw
