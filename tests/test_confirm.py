"""Tests for the cross-identity confirmer and the verdict wiring."""

import httpx

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import Probe, confirm, replay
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

    def fake_get(_path, identity):
        # The resource is PROTECTED (unauthenticated is denied) but any AUTHENTICATED user can
        # read it — a real IDOR. identity is None for the negative-control request.
        if identity is None:
            return {"error": "unauthorized"}
        return {"servedTo": identity.label, "document": doc}

    assert replay(_poc(), TARGET, http_get=fake_get) is True
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.CONFIRMED


def test_public_resource_does_not_confirm() -> None:
    # Gap 2 negative control: both identities AND an unauthenticated request see the SAME object,
    # so it is public, not an IDOR — matching responses must NOT confirm.
    public = {"id": 2, "title": "Public product listing"}

    def fake_get(_path, identity):
        return {"servedTo": getattr(identity, "label", "anon"), "document": public}

    assert replay(_poc(), TARGET, http_get=fake_get) is False
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.NEEDS_VALIDATION


def test_unresolved_response_selector_stays_unconfirmed() -> None:
    finding = _finding()
    assert finding.poc is not None and finding.poc.replay is not None
    assertion = finding.poc.replay.assertion
    assertion.compare_pointer = assertion.object_path

    def fake_get(_path, identity):
        if identity is None:
            return {"error": "unauthorized"}
        return {"document": {"id": 2}}

    assert confirm(finding, TARGET, http_get=fake_get) is Verdict.NEEDS_VALIDATION


def test_unavailable_anonymous_control_does_not_confirm(monkeypatch) -> None:
    # ADR-0019: a temporarily unavailable control (503) must NOT be read as proof of denial.
    # This was the recorded false-positive defect; the confirmer now carries response status.
    def fake_get(url, *, headers, timeout):
        if not headers:
            return httpx.Response(503, json={"error": "temporarily unavailable"})
        return httpx.Response(200, json={"document": {"id": 2}})

    monkeypatch.setattr(httpx, "get", fake_get)

    assert confirm(_finding(), TARGET) is Verdict.NEEDS_VALIDATION


def test_inconclusive_control_via_seam_does_not_confirm() -> None:
    # Same defect exercised through the http_get seam: the anon control is a 5xx => inconclusive.
    doc = {"id": 2, "body": "CONFIDENTIAL"}

    def fake_get(_path, identity):
        if identity is None:
            return Probe(body={"error": "unavailable"}, status=503)
        return Probe(body={"document": doc}, status=200)

    assert replay(_poc(), TARGET, http_get=fake_get) is False
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.NEEDS_VALIDATION


def test_genuine_denial_by_status_confirms() -> None:
    # A real IDOR: both authenticated identities read the victim's object; the anonymous control
    # is a conclusive 401 denial (not public, not inconclusive) => confirmed.
    doc = {"id": 2, "body": "CONFIDENTIAL"}

    def fake_get(_path, identity):
        if identity is None:
            return Probe(body={"error": "forbidden"}, status=401)
        return Probe(body={"document": doc}, status=200)

    assert replay(_poc(), TARGET, http_get=fake_get) is True
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.CONFIRMED


def test_failed_exploit_request_does_not_confirm() -> None:
    # If the exploit request itself does not succeed (5xx), there is no observed leak to confirm.
    def fake_get(_path, identity):
        return Probe(body=None, status=500)

    assert replay(_poc(), TARGET, http_get=fake_get) is False
    assert confirm(_finding(), TARGET, http_get=fake_get) is Verdict.NEEDS_VALIDATION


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
