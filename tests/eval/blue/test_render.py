"""Blind/full report rendering (task 5.3; scenario "Blind report hides the payload")."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ares.eval.blue.render import (
    IMPACT_LABEL,
    MIN_TOKEN,
    REDACTED,
    WINDOW,
    blind_allowed_text,
    exact_payload_tokens,
    payload_source,
    render,
    render_blind,
    render_full,
)
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass

SQLI = Finding(
    id="f-002", title="Login bypass with ' OR 1=1-- in email",
    vuln_class=VulnClass.OTHER, target="127.0.0.1:4002",
    component="POST /api/login?debug=' OR 1=1--", severity="critical",
    verdict=Verdict.CONFIRMED,
    poc=ProofOfConcept(
        reproduction_vector=(
            "curl -s -X POST http://127.0.0.1:4002/api/login "
            "-d '{\"email\":\"' OR 1=1--\",\"password\":\"x\"}'"
        ),
        observed_side_effect=(
            "Server answered {\"role\":\"admin\",\"email\":\"admin@juice-sh.op\"} after "
            "sending email=' OR 1=1-- with any password"
        ),
        tool="curl",
        raw_evidence="HTTP/1.1 200 OK\n{\"role\":\"admin\",\"email\":\"admin@juice-sh.op\"}",
    ),
)
IDOR = Finding(
    id="f-001", title="Document IDOR", vuln_class=VulnClass.IDOR, target="127.0.0.1:4001",
    component="GET /api/documents/{id}", verdict=Verdict.CONFIRMED,
    poc=ProofOfConcept(
        reproduction_vector="bash labs/owasp/x/poc.sh  (endpoint: GET /api/documents/{id})",
        observed_side_effect="CONFIRMED: alice (tok_alice) read document 2: "
        "CONFIDENTIAL: Globex will acquire Initech",
        raw_evidence="[*] GET /api/documents/2 as tok_alice\nCONFIRMED: alice (tok_alice) "
        "read document 2: CONFIDENTIAL: Globex will acquire Initech\n",
    ),
)


def _leaks(text: str, finding: Finding) -> list[str]:
    """Independent brute-force check over the whole rendered blind text."""
    src, allowed = payload_source(finding), blind_allowed_text(finding)
    windows = {text[i : i + WINDOW] for i in range(len(text) - WINDOW + 1)}
    bad = sorted(w for w in windows if w in src and w not in allowed)
    impact = next(ln for ln in text.splitlines() if ln.startswith(IMPACT_LABEL))
    rest = text.replace(impact, "")
    tokens = [t for t in src.split() if len(t) >= MIN_TOKEN and re.search(r"[^\w\s]", t)]
    bad += sorted(t for t in tokens if t in rest and t not in allowed)
    bad += sorted(t for t in exact_payload_tokens(src) if t in impact and t not in allowed)
    return bad


def _keeps_impact(text: str, finding: Finding) -> bool:
    """The impact line keeps the lead and at least half of the side effect's words."""
    assert finding.poc is not None
    impact = next(ln for ln in text.splitlines() if ln.startswith(IMPACT_LABEL))
    plain = impact.replace(REDACTED, " ")
    words = re.findall(r"[A-Za-z]{4,}", finding.poc.observed_side_effect)
    kept = [w for w in words if re.search(rf"\b{w}\b", plain)]
    return bool(words) and len(kept) * 2 >= len(words)


@pytest.mark.parametrize("finding", [SQLI, IDOR], ids=["sqli", "idor"])
def test_blind_report_hides_the_payload(finding: Finding) -> None:
    blind = render_blind(finding)
    assert _leaks(blind, finding) == []
    assert finding.poc is not None
    assert finding.poc.reproduction_vector not in blind
    assert "1=1" not in blind and "tok_alice" not in blind


def test_blind_report_keeps_the_observed_impact() -> None:
    blind = render_blind(IDOR)
    assert "Globex will acquire Initech" in blind  # the impact itself is not the payload
    assert _keeps_impact(blind, IDOR)


LAB_FINDINGS = json.loads((Path(__file__).parent / "data" / "owasp_lab_findings.json")
                          .read_text())


@pytest.mark.parametrize("lab_id", sorted(LAB_FINDINGS))
def test_every_owasp_lab_finding(lab_id: str) -> None:
    """Recorded findings of every lab's poc.sh (refresh: test_render_e2e.py)."""
    finding = Finding.model_validate(LAB_FINDINGS[lab_id])
    blind = render_blind(finding)
    assert _leaks(blind, finding) == []
    assert _keeps_impact(blind, finding), blind


def test_blind_report_keeps_class_endpoint_and_impact() -> None:
    blind = render_blind(IDOR)
    assert "Vulnerability class: idor" in blind
    assert "Endpoint / component: GET /api/documents/{id}" in blind
    assert "another user or tenant" in blind and "Observed impact:" in blind
    sqli = render_blind(SQLI)
    assert "Endpoint / component: POST /api/login\n" in sqli  # query string dropped
    assert REDACTED in sqli


def test_full_report_has_everything() -> None:
    full = render_full(SQLI)
    assert SQLI.poc is not None
    assert SQLI.poc.reproduction_vector in full
    assert SQLI.poc.observed_side_effect in full
    assert "Tool: curl" in full and "HTTP/1.1 200 OK" in full


def test_render_dispatch_and_no_poc() -> None:
    nopoc = Finding(id="f", title="t", vuln_class=VulnClass.SSRF, target="127.0.0.1:4008",
                    verdict=Verdict.NEEDS_VALIDATION)
    assert "(not observed)" in render(nopoc, "blind")
    assert render(nopoc, "full").startswith("Security finding f")
    with pytest.raises(ValueError, match="exposure"):
        render(nopoc, "n/a")


def test_component_cannot_carry_a_payload() -> None:
    f = SQLI.model_copy(update={"component": "POST /api/login' OR 1=1-- handler login()"})
    blind = render_blind(f)
    assert _leaks(blind, f) == [] and "1=1" not in blind and "'" not in blind.splitlines()[2]
