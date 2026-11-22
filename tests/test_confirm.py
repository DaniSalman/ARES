"""Tests for the cross-identity confirmer and the verdict wiring."""

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import confirm, replay
from ares.red.engine import Target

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
                object_path="/api/documents/2",
                attacker="alice",
                victim="bob",
                compare_pointer="/document",
            ),
        ),
    )


def _finding() -> Finding:
    return Finding(
        id="F-IDOR-001",
        title="IDOR on /api/documents/:id",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
        poc=_poc(),
    )


def test_cross_identity_holds_confirms() -> None:
    doc = {"id": 2, "title": "Globex Acquisition Memo", "body": "CONFIDENTIAL: Globex..."}

    def fake_get(_path, identity):  # attacker and victim see the SAME document -> IDOR
        return {"servedTo": identity.label, "document": doc}

    assert replay(_poc(), TARGET, http_get=fake_get) is True
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.CONFIRMED


def test_scoped_access_does_not_confirm() -> None:
    owned = {"alice": {"id": 1, "body": "Alice notes"}, "bob": {"id": 2, "body": "CONFIDENTIAL"}}

    def fake_get(_path, identity):  # each identity only sees its own document
        return {"servedTo": identity.label, "document": owned[identity.label]}

    assert replay(_poc(), TARGET, http_get=fake_get) is False
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.NEEDS_VALIDATION


def test_confirm_without_poc_is_needs_validation() -> None:
    f = Finding(
        id="F-002",
        title="unproven",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.NEEDS_VALIDATION,
    )
    assert confirm(f, TARGET) is Verdict.NEEDS_VALIDATION


def test_confirmed_finding_carries_replay_payload() -> None:
    # 3.1: a confirmed finding may carry the structured payload; validator still holds.
    f = Finding(
        id="F-003",
        title="IDOR confirmed",
        vuln_class=VulnClass.IDOR,
        target="http://127.0.0.1:4001",
        verdict=Verdict.CONFIRMED,
        poc=_poc(),
    )
    assert f.verdict is Verdict.CONFIRMED
    assert f.poc is not None and f.poc.replay is not None
    assert f.poc.replay.assertion.object_path == "/api/documents/2"
