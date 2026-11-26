"""Tests for the fact recording discipline (confidence + non-empty one-line evidence)."""

import pytest

from ares.red.graph.store import FindingDiscipline, Store
from ares.red.graph.types import Confidence


def test_fact_requires_confidence_and_evidence(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_fact(
            "r1", confidence=Confidence.OBSERVED, evidence="param id reflects in response"
        )
        node = store.get_node(node_id)
        assert node["kind"] == "fact"
        assert node["confidence"] == "observed"
        assert node["evidence"] == "param id reflects in response"


def test_empty_evidence_is_rejected(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(FindingDiscipline):
            store.record_fact("r1", confidence=Confidence.OBSERVED, evidence="")
        with pytest.raises(FindingDiscipline):
            store.record_fact("r1", confidence=Confidence.OBSERVED, evidence="   ")
        assert store.nodes_by_kind("r1", "fact") == []


def test_multiline_evidence_is_rejected(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(FindingDiscipline):
            store.record_fact(
                "r1", confidence=Confidence.INFERRED, evidence="line one\nline two"
            )


def test_unknown_confidence_is_rejected(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(ValueError):
            store.record_fact("r1", confidence="pretty-sure", evidence="x")


def test_negative_observation_is_a_fact(tmp_path) -> None:
    # "not injectable" is a first-class inferred fact, not a dropped result.
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_fact(
            "r1",
            confidence=Confidence.INFERRED,
            evidence="param q is not injectable (no reflection, no error delta)",
        )
        node = store.get_node(node_id)
        assert node["kind"] == "fact"
        assert node["confidence"] == "inferred"


def test_confidence_accepts_string(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_fact("r1", confidence="observed", evidence="seen directly")
        assert store.get_node(node_id)["confidence"] == "observed"
