"""Fixed enums for the Red agent's knowledge graph.

These are the typed vocabularies the dual-graph model is built on: asset types,
exploration node kinds, lineage edge relations, and fact confidence. The verdict
taxonomy (:class:`Verdict`) and vulnerability classes (:class:`VulnClass`) are the
project's single source of truth, so they are imported and re-exported from
:mod:`ares.findings` rather than redefined here (see the knowledge-graph change's
design decision D4: the confirmer owns the verdict taxonomy).

Every enum is a :class:`~enum.StrEnum`, so an unknown value raises ``ValueError``
on construction — the graph rejects an asset, node, or edge of an unknown type.
"""

from __future__ import annotations

from enum import StrEnum

# Re-exported so the graph and the finding schema share one verdict taxonomy.
from ares.findings import Verdict, VulnClass

__all__ = [
    "AssetType",
    "Confidence",
    "EdgeRelation",
    "NodeKind",
    "Verdict",
    "VulnClass",
]


class AssetType(StrEnum):
    """The fixed set of discovered-asset types in the global asset graph."""

    ROOT_DOMAIN = "root_domain"
    IP = "ip"
    SUBDOMAIN = "subdomain"
    APP = "app"
    SERVICE = "service"
    ENDPOINT = "endpoint"


class NodeKind(StrEnum):
    """The fixed set of per-run exploration (reasoning) node kinds."""

    BEGIN = "begin"
    GOAL = "goal"
    INTENT = "intent"
    FACT = "fact"
    FINDING = "finding"
    HINT = "hint"
    # v2 (red-graph-memory): a persistent summary of a cold block. It never grounds an
    # intent (derived_from parents stay fact/finding) and never authorizes anything.
    SUMMARY = "summary"


class EdgeRelation(StrEnum):
    """The fixed set of typed, directed lineage edge relations."""

    SPAWNS = "spawns"
    DERIVED_FROM = "derived_from"
    YIELDS = "yields"
    PROVES = "proves"
    # The belief-update back edge (Intentest parity, ADR-0015): a verified intent
    # produces a new fact. Parent = intent, child = fact; closes the
    # fact -> intent -> fact cycle. See lineage.validate_edge.
    PRODUCES = "produces"
    # v2 (red-graph-memory): summary -> member (intent or fact). A view-layer relation:
    # it never carries heat, never joins blocks, and is never causal lineage.
    COVERS = "covers"


class Confidence(StrEnum):
    """How a fact was learned: seen directly, or reasoned."""

    OBSERVED = "observed"  # seen directly in tool output
    INFERRED = "inferred"  # reasoned, not directly seen
