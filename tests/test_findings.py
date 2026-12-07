"""Tests for the finding schema — especially the 'confirmed needs a PoC' rule."""

import pytest
from pydantic import ValidationError

from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass


def _poc() -> ProofOfConcept:
    return ProofOfConcept(
        reproduction_vector="GET /rest/track-order/5 with another user's order id",
        observed_side_effect="returned order record belonging to a different user",
        tool="http-probe",
    )


def test_confirmed_requires_poc() -> None:
    with pytest.raises(ValidationError):
        Finding(
            id="F-001",
            title="IDOR on order tracking",
            vuln_class=VulnClass.IDOR,
            target="http://localhost:3000",
            verdict=Verdict.CONFIRMED,  # no poc -> must fail
        )


def test_confirmed_with_poc_is_valid() -> None:
    f = Finding(
        id="F-001",
        title="IDOR on order tracking",
        vuln_class=VulnClass.IDOR,
        target="http://localhost:3000",
        verdict=Verdict.CONFIRMED,
        poc=_poc(),
    )
    assert f.verdict is Verdict.CONFIRMED
    assert f.poc is not None


@pytest.mark.parametrize("field", ["reproduction_vector", "observed_side_effect"])
@pytest.mark.parametrize("value", ["", " \t\n "])
def test_confirmed_rejects_blank_evidence(field: str, value: str) -> None:
    proof = _poc().model_dump()
    proof[field] = value
    with pytest.raises(ValidationError, match="nonblank"):
        Finding(
            id="F-001",
            title="Order authorization finding",
            vuln_class=VulnClass.IDOR,
            target="http://localhost:3000",
            verdict=Verdict.CONFIRMED,
            poc=ProofOfConcept.model_validate(proof),
        )


def test_needs_validation_without_poc_is_allowed() -> None:
    f = Finding(
        id="F-002",
        title="Possible SSRF in image fetch",
        vuln_class=VulnClass.SSRF,
        target="http://localhost:3000",
        verdict=Verdict.NEEDS_VALIDATION,
    )
    assert f.verdict is Verdict.NEEDS_VALIDATION


def test_severity_pattern_enforced() -> None:
    with pytest.raises(ValidationError):
        Finding(
            id="F-003",
            title="x",
            vuln_class=VulnClass.OTHER,
            target="http://localhost:3000",
            severity="catastrophic",  # not in the allowed set
            verdict=Verdict.REJECTED,
        )
