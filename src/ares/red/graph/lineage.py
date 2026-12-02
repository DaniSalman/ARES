"""Edge-legality rules for the exploration graph.

:func:`validate_edge` is the sole guard on a lineage edge. It rejects an edge of
an unknown relation and enforces the structural lineage invariants: an intent's
justification must be *evidence*, so a ``derived_from`` edge's parent must be a
``fact`` or a ``finding`` — never another intent or goal; and a ``produces``
(belief-update) edge must go from an ``intent`` to a ``fact`` (ADR-0015).
"""

from __future__ import annotations

from ares.red.graph.types import EdgeRelation, NodeKind

__all__ = ["IllegalEdge", "validate_edge"]

# A derived_from edge points from the node that justifies to the node derived
# from it; the justifying parent must be evidence.
_DERIVED_FROM_PARENTS: frozenset[NodeKind] = frozenset({NodeKind.FACT, NodeKind.FINDING})


class IllegalEdge(ValueError):
    """Raised when a lineage edge is of an unknown relation or breaks a lineage rule."""


def validate_edge(
    relation: EdgeRelation | str,
    parent_kind: NodeKind,
    child_kind: NodeKind,
) -> EdgeRelation:
    """Validate a directed edge ``parent -[relation]-> child`` and return the relation.

    ``parent_kind`` is the node the edge originates from (for a ``derived_from``
    edge, the justification the child is derived from). Raises
    :class:`IllegalEdge` when ``relation`` is not a known
    :class:`~ares.red.graph.types.EdgeRelation`, or when a ``derived_from`` edge's
    parent is not a ``fact`` or ``finding``.
    """
    try:
        rel = EdgeRelation(relation)
    except ValueError as exc:
        raise IllegalEdge(f"{relation!r} is not a known edge relation") from exc

    if rel is EdgeRelation.DERIVED_FROM and parent_kind not in _DERIVED_FROM_PARENTS:
        raise IllegalEdge(
            f"a derived_from edge must derive from a fact or finding, "
            f"not a {parent_kind}"
        )

    # A produces edge is the belief-update back edge: a verified intent produces a
    # new fact. Parent must be an intent, child must be a fact (ADR-0015 / G1).
    if rel is EdgeRelation.PRODUCES and (
        parent_kind is not NodeKind.INTENT or child_kind is not NodeKind.FACT
    ):
        raise IllegalEdge(
            f"a produces edge must go from an intent to a fact, "
            f"not {parent_kind} -> {child_kind}"
        )
    # A covers edge is the v2 summary-membership view layer: summary -> intent|fact.
    if rel is EdgeRelation.COVERS and (
        parent_kind is not NodeKind.SUMMARY
        or child_kind not in (NodeKind.INTENT, NodeKind.FACT)
    ):
        raise IllegalEdge(
            f"a covers edge must go from a summary to an intent or fact, "
            f"not {parent_kind} -> {child_kind}"
        )
    return rel
