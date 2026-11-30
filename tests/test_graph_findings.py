"""Tests for the finding confirmation discipline (ARES rule #2 / design D4).

A finding is a distinct node kind from a fact; its verdict may only be set by the
confirmer. These drive the store with a FAKE confirmer (a ``confirm_fn`` matching
``ares.red.confirm.confirm``'s signature that returns a scripted ``Verdict``), so
no network is touched.
"""

import pytest

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.engine import Target
from ares.red.graph.store import FindingDiscipline, Store
from ares.red.graph.types import NodeKind

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


def _poc() -> ProofOfConcept:
    return ProofOfConcept(
        reproduction_vector="GET /api/documents/2 as tok_alice returns Bob's document",
        observed_side_effect="cross-tenant document returned to a non-owner",
        replay=ReplayPlan(
            base_url="http://127.0.0.1:4001",
            identities=[
                ReplayIdentity(label="alice", header_value="Bearer tok_alice"),
                ReplayIdentity(label="bob", header_value="Bearer tok_bob"),
            ],
            assertion=CrossIdentityAssertion(
                object_path="/api/documents/2", attacker="alice", victim="bob"
            ),
        ),
    )


def _finding_with_poc() -> Finding:
    return Finding(
        id="F-IDOR-001",
        title="IDOR on /api/documents/:id",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=_poc(),
    )


def _fake_confirmer(result: Verdict):
    """Return a confirm_fn that ignores its inputs and returns ``result``."""

    def _confirm(finding, target, *, guard=None, http_get=None) -> Verdict:
        return result

    return _confirm


def test_direct_confirmed_write_is_rejected(tmp_path) -> None:
    # No public path to a finding node at all (let alone a confirmed one).
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(FindingDiscipline):
            store.add_node("r1", NodeKind.FINDING, verdict="confirmed")
        with pytest.raises(FindingDiscipline):
            store.add_node("r1", NodeKind.FINDING, verdict="needs_validation")
        assert store.nodes_by_kind("r1", NodeKind.FINDING) == []


def test_confirmer_confirmed_stamps_confirmed(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_finding(
            _finding_with_poc(),
            TARGET,
            "r1",
            confirm_fn=_fake_confirmer(Verdict.CONFIRMED),
        )
        node = store.get_node(node_id)
        assert node["kind"] == "finding"
        assert node["verdict"] == "confirmed"
        assert node["state"] == "confirmed"


def test_confirmer_needs_validation_does_not_confirm(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_finding(
            _finding_with_poc(),
            TARGET,
            "r1",
            confirm_fn=_fake_confirmer(Verdict.NEEDS_VALIDATION),
        )
        node = store.get_node(node_id)
        assert node["verdict"] == "needs_validation"
        assert node["verdict"] != "confirmed"


def test_generic_state_change_cannot_override_a_verdict(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_finding(
            _finding_with_poc(),
            TARGET,
            "r1",
            confirm_fn=_fake_confirmer(Verdict.NEEDS_VALIDATION),
        )
        with pytest.raises(FindingDiscipline, match="confirmer"):
            store.set_state(node_id, "confirmed")
        with pytest.raises(FindingDiscipline, match="only a finding"):
            store.add_node("r1", NodeKind.FACT, verdict="confirmed")

        node = store.get_node(node_id)
        assert node["state"] == node["verdict"] == Verdict.NEEDS_VALIDATION
        assert store.get_finding(node_id).verdict == Verdict.NEEDS_VALIDATION


def test_finding_without_poc_is_rejected(tmp_path) -> None:
    # A "looks injectable" suspicion with no PoC cannot be a finding.
    suspicion = Finding(
        id="F-002",
        title="param looks injectable",
        vuln_class=VulnClass.OTHER,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=None,
    )
    with Store(tmp_path / "g.db") as store:
        with pytest.raises(FindingDiscipline):
            store.record_finding(
                suspicion, TARGET, "r1", confirm_fn=_fake_confirmer(Verdict.CONFIRMED)
            )
        assert store.nodes_by_kind("r1", NodeKind.FINDING) == []


def test_finding_round_trips_with_full_payload(tmp_path) -> None:
    finding = _finding_with_poc().model_copy(
        update={"title": "Fixture at https://example.invalid/item?credential=fixture-secret"}
    )
    with Store(tmp_path / "g.db") as store:
        node_id = store.record_finding(
            finding,
            TARGET,
            "r1",
            confirm_fn=_fake_confirmer(Verdict.CONFIRMED),
        )
        assert store.get_node(node_id)["label"] == "Fixture at https://example.invalid/item"
        restored = store.get_finding(node_id)
        assert restored is not None
        assert restored.title == "Fixture at https://example.invalid/item"
        assert restored.id == "F-IDOR-001"
        assert restored.vuln_class is VulnClass.IDOR
        assert restored.severity == "medium"
        assert restored.verdict is Verdict.CONFIRMED  # stamped by the confirmer
        assert restored.poc is not None
        assert restored.poc.replay is not None
        assert restored.poc.replay.assertion.object_path == "/api/documents/2"
        assert restored.poc.replay.identities[0].header_value == "Bearer tok_alice"


def test_get_finding_returns_none_for_a_fact(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact_id = store.record_fact("r1", confidence="observed", evidence="x")
        assert store.get_finding(fact_id) is None


def test_finding_and_fact_are_distinct_kinds(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        finding_id = store.record_finding(
            _finding_with_poc(),
            TARGET,
            "r1",
            confirm_fn=_fake_confirmer(Verdict.CONFIRMED),
        )
        fact_id = store.record_fact(
            "r1", confidence="observed", evidence="endpoint returns other users' docs"
        )
        assert store.get_node(finding_id)["kind"] == "finding"
        assert store.get_node(fact_id)["kind"] == "fact"
