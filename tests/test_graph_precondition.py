"""Tests for the grounded-intent precondition (ADR-0015 / G2).

An intent may be authorized to run (``open``/``paused`` -> ``running``) only when it
is grounded in a *verified* justification: a ``fact`` with confidence ``observed`` or
state ``origin``, or a ``confirmed`` finding. An ``inferred``-only chain cannot
self-authorize. The gate lives in ``Store.set_state`` and leaves the node unchanged on
refusal. This is an anti-hallucination / anti-injection guard on intent *authorization*,
not a scope control (tool scope stays with the GuardedRunner).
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
from ares.red.graph.states import IllegalTransition
from ares.red.graph.store import Store, UngroundedIntent
from ares.red.graph.types import EdgeRelation, NodeKind

TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")


def _confirmed_finding(store: Store, run: str = "r1") -> int:
    poc = ProofOfConcept(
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
    )
    finding = Finding(
        id="F-IDOR-001",
        title="IDOR on /api/documents/:id",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=poc,
    )

    def _confirm(f, t, *, guard=None, http_get=None) -> Verdict:
        return Verdict.CONFIRMED

    return store.record_finding(finding, TARGET, run, confirm_fn=_confirm)


def test_intent_grounded_by_observed_fact_can_run(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.record_fact("r1", confidence="observed", evidence="GET /doc/2 leaked")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        assert store.is_grounded(intent) is True
        assert store.set_state(intent, "running") == "running"


def test_ungrounded_intent_cannot_run_and_stays_open(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        assert store.is_grounded(intent) is False
        with pytest.raises(UngroundedIntent):
            store.set_state(intent, "running")
        assert store.get_node(intent)["state"] == "open"  # unchanged


def test_inferred_only_grounding_does_not_authorize(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        fact = store.record_fact("r1", confidence="inferred", evidence="likely injectable")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, fact, intent)
        assert store.is_grounded(intent) is False
        with pytest.raises(UngroundedIntent):
            store.set_state(intent, "running")
        assert store.get_node(intent)["state"] == "open"


def test_origin_fact_grounds_an_intent(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        seed = store.add_node("r1", NodeKind.FACT, state="origin", label="target briefing")
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, seed, intent)
        assert store.is_grounded(intent) is True
        assert store.set_state(intent, "running") == "running"


def test_confirmed_finding_grounds_an_intent(tmp_path) -> None:
    with Store(tmp_path / "g.db") as store:
        finding = _confirmed_finding(store)
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        store.add_edge(EdgeRelation.DERIVED_FROM, finding, intent)
        assert store.is_grounded(intent) is True
        assert store.set_state(intent, "running") == "running"


def test_ungrounded_intent_refusal_is_an_illegal_transition(tmp_path) -> None:
    # UngroundedIntent subclasses IllegalTransition, so existing refuse-handling catches it.
    with Store(tmp_path / "g.db") as store:
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        with pytest.raises(IllegalTransition):
            store.set_state(intent, "running")


def test_precondition_only_gates_the_running_transition(tmp_path) -> None:
    # An ungrounded intent may still be soft-deleted (a non-running transition).
    with Store(tmp_path / "g.db") as store:
        intent = store.add_node("r1", NodeKind.INTENT, state="open")
        assert store.set_state(intent, "deleted") == "deleted"
