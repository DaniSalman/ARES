"""Deployment identity records for the adversarial repair loop (handoff R02).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md`` (§10, §12).

A *deployment* is one built-and-running instance of a specific source tree. Its
**identity** binds the source commit and a content hash of the exported tree, so
that execution evidence (``contracts.ExecutionEvidence.deployment_id``) can never
be silently attributed to a different build — the four-axis separation in
``contracts`` is worthless if "the thing we tested" is ambiguous.

Plain frozen records; nothing here starts, stops, or reaches a process. The
controller (R07) does the building/serving and records the identity here; scope
enforcement of ``base_url`` stays in ``src/ares/scope`` and the controller.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import StringConstraints

from ares.game.contracts import Id, Label, Provenance, Sha256, _Record

# A git object name: a short or full lowercase-hex SHA-1/SHA-256 ref.
GitSha = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{7,64}$")]


class SourceLineage(StrEnum):
    """Which source a deployment was built from (handoff §13.1).

    The loop only ever builds and challenges source that is either the current
    **accepted** (selected) parent or a **provisional** Blue candidate not yet
    reviewed-and-selected. Keeping the lineage on the identity means a challenge
    result is never mistaken for a verdict about the accepted baseline.
    """

    BASE = "base"  # the untouched starting commit
    ACCEPTED = "accepted"  # a parent the planner review-selected
    PROVISIONAL = "provisional"  # a candidate under challenge, not yet selected


class DeploymentIdentity(_Record):
    """The identity of one built instance of a source tree (§10, §12).

    ``deployment_id`` is derived deterministically from the source commit and the
    tree hash, so the same source always yields the same identity and two
    different builds can never collide.
    """

    deployment_id: Id
    candidate_id: Id
    source_commit: GitSha
    source_tree_sha256: Sha256
    lineage: SourceLineage
    base_url: Label | None = None  # where it is served, once served (must be in scope)
    provenance: Provenance

    @classmethod
    def derive(
        cls,
        *,
        candidate_id: Id,
        source_commit: GitSha,
        source_tree_sha256: Sha256,
        lineage: SourceLineage,
        provenance: Provenance,
        base_url: Label | None = None,
    ) -> DeploymentIdentity:
        """Build an identity with a stable id from the source commit + tree hash."""
        deployment_id = f"dep-{source_commit[:12]}-{source_tree_sha256[:8]}"
        return cls(
            deployment_id=deployment_id,
            candidate_id=candidate_id,
            source_commit=source_commit,
            source_tree_sha256=source_tree_sha256,
            lineage=lineage,
            base_url=base_url,
            provenance=provenance,
        )
