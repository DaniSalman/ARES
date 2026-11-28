"""Edge-legality rules for the exploration graph.

:func:`validate_edge` is the sole guard on a lineage edge. It rejects an edge of
an unknown relation and enforces the one structural lineage invariant this change
requires: an intent's justification must be *evidence*, so a ``derived_from``
edge's parent must be a ``fact`` or a ``finding`` — never another intent or goal.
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
    return rel
