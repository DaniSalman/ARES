"""Tests for exploration-graph edge legality."""

import pytest

from ares.red.graph.lineage import IllegalEdge, validate_edge
from ares.red.graph.types import EdgeRelation, NodeKind


def test_intent_derived_from_fact_is_accepted() -> None:
    assert (
        validate_edge(EdgeRelation.DERIVED_FROM, NodeKind.FACT, NodeKind.INTENT)
        is EdgeRelation.DERIVED_FROM
    )


def test_intent_derived_from_finding_is_accepted() -> None:
    validate_edge(EdgeRelation.DERIVED_FROM, NodeKind.FINDING, NodeKind.INTENT)


def test_intent_derived_from_intent_is_rejected() -> None:
    with pytest.raises(IllegalEdge):
        validate_edge(EdgeRelation.DERIVED_FROM, NodeKind.INTENT, NodeKind.INTENT)


def test_derived_from_goal_is_rejected() -> None:
    with pytest.raises(IllegalEdge):
        validate_edge(EdgeRelation.DERIVED_FROM, NodeKind.GOAL, NodeKind.INTENT)


def test_unknown_relation_is_rejected() -> None:
    with pytest.raises(IllegalEdge):
        validate_edge("entails", NodeKind.FACT, NodeKind.INTENT)


def test_non_derived_from_relations_ignore_parent_kind() -> None:
    # spawns/yields/proves carry no derived_from evidence rule.
    assert (
        validate_edge(EdgeRelation.YIELDS, NodeKind.INTENT, NodeKind.FINDING)
        is EdgeRelation.YIELDS
    )
    assert (
        validate_edge("spawns", NodeKind.BEGIN, NodeKind.GOAL) is EdgeRelation.SPAWNS
    )


def test_produces_intent_to_fact_is_accepted() -> None:
    # The belief-update back edge: a verified intent produces a new fact (G1).
    assert (
        validate_edge(EdgeRelation.PRODUCES, NodeKind.INTENT, NodeKind.FACT)
        is EdgeRelation.PRODUCES
    )


def test_produces_with_non_intent_parent_is_rejected() -> None:
    with pytest.raises(IllegalEdge):
        validate_edge(EdgeRelation.PRODUCES, NodeKind.FACT, NodeKind.FACT)


def test_produces_with_non_fact_child_is_rejected() -> None:
    with pytest.raises(IllegalEdge):
        validate_edge(EdgeRelation.PRODUCES, NodeKind.INTENT, NodeKind.FINDING)
