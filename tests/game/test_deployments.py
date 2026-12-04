"""R02 deployment identity: a build is bound to an exact source tree."""

from __future__ import annotations

from datetime import UTC, datetime

from ares.game.contracts import Provenance
from ares.game.deployments import DeploymentIdentity, SourceLineage

_PROV = Provenance(recorded_by="controller", recorded_at=datetime(2026, 12, 4, tzinfo=UTC))
_TREE = "a" * 64
_OTHER = "b" * 64


def _derive(commit: str, tree: str, lineage: SourceLineage) -> DeploymentIdentity:
    return DeploymentIdentity.derive(
        candidate_id="cand-1",
        source_commit=commit,
        source_tree_sha256=tree,
        lineage=lineage,
        provenance=_PROV,
    )


def test_same_source_yields_same_identity() -> None:
    a = _derive("0123456789abcdef", _TREE, SourceLineage.ACCEPTED)
    b = _derive("0123456789abcdef", _TREE, SourceLineage.ACCEPTED)
    assert a.deployment_id == b.deployment_id
    assert a == b


def test_different_tree_yields_different_identity() -> None:
    a = _derive("0123456789abcdef", _TREE, SourceLineage.PROVISIONAL)
    b = _derive("0123456789abcdef", _OTHER, SourceLineage.PROVISIONAL)
    assert a.deployment_id != b.deployment_id


def test_lineage_is_recorded() -> None:
    d = _derive("0123456789abcdef", _TREE, SourceLineage.PROVISIONAL)
    assert d.lineage is SourceLineage.PROVISIONAL
    assert d.base_url is None
