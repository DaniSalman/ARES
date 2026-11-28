"""Tests for lineage-traversal read helpers (fact -> intent -> finding)."""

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
from ares.red.graph.store import Store
from ares.red.graph.types import EdgeRelation, NodeKind

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


def _finding_with_poc() -> Finding:
    return Finding(
        id="F-IDOR-001",
        title="IDOR on /api/documents/:id",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=ProofOfConcept(
            reproduction_vector="GET /api/documents/2 as alice returns bob's doc",
            observed_side_effect="cross-tenant document returned",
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
        ),
    )


def _confirmed(finding, target, *, guard=None, http_get=None) -> Verdict:
    return Verdict.CONFIRMED


def test_fact_to_intent_to_finding_lineage(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact_id = store.record_fact(
            "r1", confidence="observed", evidence="/api/documents/:id has no ownership check"
        )
        intent_id = store.add_node("r1", NodeKind.INTENT, state="open")
        finding_id = store.record_finding(
            _finding_with_poc(), TARGET, "r1", confirm_fn=_confirmed
        )

        store.add_edge(EdgeRelation.DERIVED_FROM, fact_id, intent_id)
        store.add_edge(EdgeRelation.YIELDS, intent_id, finding_id)

        facts = store.justifying_facts(intent_id)
        findings = store.yielded_findings(intent_id)
        assert [f["id"] for f in facts] == [fact_id]
        assert facts[0]["evidence"] == "/api/documents/:id has no ownership check"
        assert [f["id"] for f in findings] == [finding_id]
        assert findings[0]["verdict"] == "confirmed"


def test_neighbors_direction(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact_id = store.record_fact("r1", confidence="observed", evidence="e")
        intent_id = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact_id, intent_id)

        # Outgoing from the fact along derived_from reaches the intent.
        out = store.neighbors(fact_id, EdgeRelation.DERIVED_FROM, direction="out")
        assert [n["id"] for n in out] == [intent_id]
        # Incoming to the intent along derived_from reaches the fact.
        inc = store.neighbors(intent_id, EdgeRelation.DERIVED_FROM, direction="in")
        assert [n["id"] for n in inc] == [fact_id]
