"""Tests for the knowledge-graph enums: exact member sets and unknown-value rejection."""

import pytest

from ares.findings import Verdict as FindingsVerdict
from ares.red.graph.types import (
    AssetType,
    Confidence,
    EdgeRelation,
    NodeKind,
    Verdict,
    VulnClass,
)


def test_asset_type_members() -> None:
    assert {t.value for t in AssetType} == {
        "root_domain",
        "ip",
        "subdomain",
        "app",
        "service",
        "endpoint",
    }


def test_node_kind_members() -> None:
    assert {k.value for k in NodeKind} == {
        "begin",
        "goal",
        "intent",
        "fact",
        "finding",
        "hint",
        "summary",
    }


def test_edge_relation_members() -> None:
    assert {r.value for r in EdgeRelation} == {
        "spawns",
        "derived_from",
        "yields",
        "proves",
        "produces",
        "covers",
    }


def test_confidence_members() -> None:
    assert {c.value for c in Confidence} == {"observed", "inferred"}


def test_verdict_is_reexported_from_findings() -> None:
    # One source of truth: the graph re-exports the findings taxonomy, not a copy.
    assert Verdict is FindingsVerdict
    assert {v.value for v in Verdict} == {"confirmed", "needs_validation", "rejected"}


@pytest.mark.parametrize(
    "enum_cls",
    [AssetType, NodeKind, EdgeRelation, Confidence, Verdict, VulnClass],
)
def test_unknown_value_raises(enum_cls: type) -> None:
    with pytest.raises(ValueError):
        enum_cls("definitely-not-a-member")
