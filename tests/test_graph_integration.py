"""Deterministic end-to-end test of the knowledge graph.

Exercises assets + exploration + anchors + the state machine + lineage + the
confirmation discipline + persistence together, with a fake confirmer and a temp
store (no network, no key). Mirrors the shape of a real Red-loop step.
"""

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
from ares.red.graph.types import AssetType, EdgeRelation, NodeKind

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


def _finding() -> Finding:
    return Finding(
        id="F-IDOR-001",
        title="IDOR on /api/documents/:id",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        severity="high",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=ProofOfConcept(
            reproduction_vector="GET /api/documents/2 as alice returns bob's doc",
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
        ),
    )


def _fake_confirmer(result: Verdict):
    def _confirm(finding, target, *, guard=None, http_get=None) -> Verdict:
        return result

    return _confirm


def _run_full_flow(db, verdict: Verdict) -> dict[str, int]:
    """Drive the whole flow once and return the key ids. Closes the store."""
    store = Store(db)
    try:
        # Assets: a service and an endpoint; register the endpoint twice to prove dedup.
        service_id = store.upsert_asset(
            AssetType.SERVICE, {"url": "https://app.lab.test"}, task_id="r1"
        )
        endpoint_id = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/documents/2", "method": "GET"},
            task_id="r1",
        )
        dup_id = store.upsert_asset(
            AssetType.ENDPOINT,
            {"url": "https://app.lab.test/api/documents/2", "method": "get"},
            task_id="r1",
        )
        assert endpoint_id == dup_id  # dedup holds within the flow

        # A fact, anchored to the endpoint it concerns.
        fact_id = store.record_fact(
            "r1",
            confidence="observed",
            evidence="/api/documents/2 returns another user's document",
        )
        store.add_anchor(fact_id, endpoint_id)

        # An intent derived from the fact, walked open -> running -> done. The
        # grounding edge is drawn BEFORE authorizing it to run: the precondition
        # (ADR-0015 / G2) requires an intent be grounded in a verified fact to run.
        intent_id = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact_id, intent_id)
        store.set_state(intent_id, "running")
        store.set_state(intent_id, "done")

        # A finding the intent yields; verdict comes ONLY from the confirmer.
        finding_id = store.record_finding(
            _finding(), TARGET, "r1", confirm_fn=_fake_confirmer(verdict)
        )
        store.add_edge(EdgeRelation.YIELDS, intent_id, finding_id)

        return {
            "service": service_id,
            "endpoint": endpoint_id,
            "fact": fact_id,
            "intent": intent_id,
            "finding": finding_id,
        }
    finally:
        store.close()


def test_end_to_end_confirmed(tmp_path) -> None:
    db = tmp_path / "graph.db"
    ids = _run_full_flow(db, Verdict.CONFIRMED)

    # Reopen a fresh process on the same file: everything must be durable.
    store = Store(db)
    try:
        # Asset dedup held across close/reopen (one endpoint row, one run).
        assert store.asset_task_ids(ids["endpoint"]) == ["r1"]
        assert store.get_asset(ids["service"]) is not None

        # The anchored fact is answerable from the asset.
        anchored = store.nodes_for_asset(ids["endpoint"])
        assert [n["id"] for n in anchored] == [ids["fact"]]

        # The intent reached its 'done' terminal state.
        assert store.get_node(ids["intent"])["state"] == "done"

        # Lineage fact -> intent -> finding is traversable.
        facts = store.justifying_facts(ids["intent"])
        findings = store.yielded_findings(ids["intent"])
        assert [f["id"] for f in facts] == [ids["fact"]]
        assert [f["id"] for f in findings] == [ids["finding"]]

        # The finding reconstructs with its PoC, and is confirmed ONLY because
        # the confirmer returned CONFIRMED.
        restored = store.get_finding(ids["finding"])
        assert restored is not None
        assert restored.verdict is Verdict.CONFIRMED
        assert restored.vuln_class is VulnClass.IDOR
        assert restored.severity == "high"
        assert restored.poc is not None
        assert restored.poc.replay is not None
    finally:
        store.close()


def test_end_to_end_needs_validation_is_not_confirmed(tmp_path) -> None:
    db = tmp_path / "graph.db"
    ids = _run_full_flow(db, Verdict.NEEDS_VALIDATION)

    store = Store(db)
    try:
        node = store.get_node(ids["finding"])
        assert node["verdict"] == "needs_validation"
        assert node["verdict"] != "confirmed"
        restored = store.get_finding(ids["finding"])
        assert restored is not None
        assert restored.verdict is Verdict.NEEDS_VALIDATION
    finally:
        store.close()
