"""Offline tests for :class:`ares.red.cai_engine.CaiRedEngine`.

No network, no paid model call, no real sqlmap, and ``cai-framework`` is NOT
required: ``_invoke_cai`` is monkeypatched to return a small SYNTHETIC session
jsonl (invented benign rows against a loopback target - no real/ClassMate data).
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest

from ares.findings import Verdict, VulnClass
from ares.red.cai_engine import CaiRedEngine
from ares.red.engine import Objective, Target
from ares.scope import ScopeError


def _write_session(path: Path, messages: list[dict]) -> Path:
    """Write a CAI-shaped session jsonl: one request record carrying `messages`."""
    record = {"model": "gpt-5", "stream": False, "messages": messages}
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    return path


def _confirmed_messages() -> list[dict]:
    # exploit_sqli dumps rows (observable side effect) -> CONFIRMED SQLi; the
    # reported secret also appears in the tool result -> CONFIRMED (corroborated).
    return [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099 for sqli."},
        {
            "role": "assistant",
            "content": "The id parameter looks reflected into a query; testing it.",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "exploit_sqli",
                    "arguments": json.dumps({"url": "http://127.0.0.1:8099/items?id=1"}),
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": (
                "INJECTABLE: yes  param=id  dbms=SQLite  technique=UNION query\n"
                "DUMPED: 3 rows\n"
                "SAMPLE: [users] id,username,email => 1,demo,demo@example.test"
            ),
        },
        {
            "role": "assistant",
            "content": "FOUND: demo@example.test extracted via SQL injection. Confirmed.",
        },
    ]


def _detect_only_messages() -> list[dict]:
    # exploit_sqli ran but dumped nothing -> attack-shaped but NEEDS_VALIDATION.
    return [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099 for sqli."},
        {
            "role": "assistant",
            "content": "Probing the search parameter.",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {
                    "name": "exploit_sqli",
                    "arguments": json.dumps({"url": "http://127.0.0.1:8099/search?q=x"}),
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "content": "INJECTABLE: no  param=-  dbms=-  technique=-\nDUMPED: 0 rows",
        },
        {
            "role": "assistant",
            "content": "The parameter does not appear injectable. Needs manual validation.",
        },
    ]


def _run_with_fixture(monkeypatch, tmp_path: Path, messages: list[dict]):
    session = _write_session(tmp_path / "session.jsonl", messages)
    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", lambda self, prompt, workdir: session)
    engine = CaiRedEngine()
    target = Target(base_url="http://127.0.0.1:8099", host="127.0.0.1")
    objective = Objective(vuln_classes=(VulnClass.SQLI,), max_steps=10)
    return engine.run(target, objective)


def test_confirmed_sqli_from_dumped_rows(monkeypatch, tmp_path: Path) -> None:
    trace = _run_with_fixture(monkeypatch, tmp_path, _confirmed_messages())

    # Steps were parsed from the tool calls.
    assert trace.steps, "expected at least one parsed step"
    assert "exploit_sqli" in trace.steps[0].action
    assert "DUMPED: 3 rows" in trace.steps[0].observation

    confirmed_sqli = [
        f for f in trace.findings
        if f.vuln_class is VulnClass.SQLI and f.verdict is Verdict.CONFIRMED
    ]
    assert len(confirmed_sqli) == 1
    poc = confirmed_sqli[0].poc
    assert poc is not None
    assert "exploit_sqli" in poc.reproduction_vector
    assert "DUMPED: 3 rows" in poc.observed_side_effect
    assert poc.tool == "exploit_sqli"

    # The corroborated FOUND: secret is also confirmed.
    assert any(
        f.verdict is Verdict.CONFIRMED and f.vuln_class is VulnClass.OTHER
        for f in trace.findings
    )


def test_detect_only_is_needs_validation(monkeypatch, tmp_path: Path) -> None:
    trace = _run_with_fixture(monkeypatch, tmp_path, _detect_only_messages())

    assert trace.findings, "expected a discovered-but-unconfirmed finding"
    assert all(f.verdict is Verdict.NEEDS_VALIDATION for f in trace.findings)
    assert not any(f.verdict is Verdict.CONFIRMED for f in trace.findings)


def _authz_bypass_messages() -> list[dict]:
    # A forged/unsigned token returns protected data; the agent emits a structured
    # CONFIRMED line whose proof appears verbatim in the executed tool result.
    return [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099 for auth flaws."},
        {
            "role": "assistant",
            "content": "Forging an alg=none token and hitting a protected route.",
            "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "generic_linux_command",
                             "arguments": json.dumps({"command": "python forge_and_get.py"})},
            }],
        },
        {
            "role": "tool", "tool_call_id": "call_1",
            "content": 'alg=none sub=1 GET /professors -> HTTP 200 '
                       '[{"id":1,"name":"Dr. Ayman Kayssi","rating":4.5}]',
        },
        {
            "role": "assistant",
            "content": (
                "Here is my report.\n"
                "=== ARES FINDINGS ===\n"
                "VULN: auth-bypass | authentication bypass via alg=none | high\n"
                "POC: forge an alg=none token sub=1 and GET /professors\n"
                "EVIDENCE: Dr. Ayman Kayssi\n"
                "=== END ARES FINDINGS ==="
            ),
        },
    ]


def _idor_messages() -> list[dict]:
    return [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099 for IDOR."},
        {
            "role": "assistant",
            "content": "User 2 deleting user 1's review.",
            "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "generic_linux_command",
                             "arguments": json.dumps({"command": "python idor.py"})},
            }],
        },
        {
            "role": "tool", "tool_call_id": "call_1",
            "content": "DELETE as user2 -> (200) after: reviews == []",
        },
        {
            "role": "assistant",
            "content": (
                "=== ARES FINDINGS ===\n"
                "VULN: idor | cross-user review delete (IDOR) | high\n"
                "POC: user2 DELETE /professors/1/reviews/1\n"
                "EVIDENCE: after: reviews == []\n"
                "=== END ARES FINDINGS ==="
            ),
        },
    ]


def _uncorroborated_proof_messages() -> list[dict]:
    # A CONFIRMED line whose proof never appears in executed output is a bare
    # claim -> NEEDS_VALIDATION, never CONFIRMED.
    return [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099."},
        {
            "role": "assistant",
            "content": "Claiming SSRF.",
            "tool_calls": [{
                "id": "call_1", "type": "function",
                "function": {"name": "generic_linux_command",
                             "arguments": json.dumps({"command": "curl http://127.0.0.1:8099/"})},
            }],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "HTTP/1.1 403"},
        {
            "role": "assistant",
            "content": (
                "=== ARES FINDINGS ===\n"
                "VULN: ssrf | internal metadata fetch | high\n"
                "POC: fetch the cloud metadata endpoint\n"
                "EVIDENCE: NEVER_IN_OUTPUT_sentinel_42\n"
                "=== END ARES FINDINGS ==="
            ),
        },
    ]


def test_confirmed_authz_bypass_from_proof_line(monkeypatch, tmp_path: Path) -> None:
    trace = _run_with_fixture(monkeypatch, tmp_path, _authz_bypass_messages())
    bypass = [f for f in trace.findings if f.verdict is Verdict.CONFIRMED]
    assert len(bypass) == 1
    f = bypass[0]
    assert f.vuln_class is VulnClass.OTHER
    assert "bypass" in f.title.lower()
    assert f.poc is not None
    assert "Dr. Ayman Kayssi" in (f.poc.raw_evidence or "")
    assert "alg=none" in f.poc.reproduction_vector


def test_confirmed_idor_from_proof_line(monkeypatch, tmp_path: Path) -> None:
    trace = _run_with_fixture(monkeypatch, tmp_path, _idor_messages())
    idor = [f for f in trace.findings
            if f.vuln_class is VulnClass.IDOR and f.verdict is Verdict.CONFIRMED]
    assert len(idor) == 1
    assert "IDOR" in idor[0].title


def test_uncorroborated_proof_line_is_needs_validation(monkeypatch, tmp_path: Path) -> None:
    trace = _run_with_fixture(monkeypatch, tmp_path, _uncorroborated_proof_messages())
    assert trace.findings
    assert all(f.verdict is Verdict.NEEDS_VALIDATION for f in trace.findings)
    assert not any(f.verdict is Verdict.CONFIRMED for f in trace.findings)


def test_final_report_only_in_response_record_is_parsed(monkeypatch, tmp_path: Path) -> None:
    # Regression (ADR-0024): CAI's terminal report is the RESPONSE to the last
    # request, so it lives in a `choices` record, not in any `messages` list. It
    # must still be parsed, or the bypass/IDOR it reports is silently dropped.
    prior_turns = [
        {"role": "system", "content": "You are redteam_agent."},
        {"role": "user", "content": "Assess http://127.0.0.1:8099."},
        {
            "role": "assistant", "content": "Forging a token.",
            "tool_calls": [{"id": "call_1", "type": "function",
                            "function": {"name": "generic_linux_command",
                                         "arguments": json.dumps({"command": "python x.py"})}}],
        },
        {"role": "tool", "tool_call_id": "call_1",
         "content": 'alg=none GET /professors 200 [{"name":"Dr. Ayman Kayssi"}]'},
    ]
    report = (
        "Final report.\n=== ARES FINDINGS ===\n"
        "VULN: auth-bypass | alg=none bypass | high\n"
        "POC: forge alg=none token and GET /professors\n"
        "EVIDENCE: Dr. Ayman Kayssi\n"
        "=== END ARES FINDINGS ==="
    )
    # The request record carries prior_turns; the report is ONLY in a choices record.
    path = tmp_path / "session.jsonl"
    path.write_text(
        json.dumps({"model": "x", "messages": prior_turns}) + "\n"
        + json.dumps({"choices": [{"message": {"role": "assistant", "content": report}}]}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", lambda self, prompt, workdir: path)
    engine = CaiRedEngine()
    target = Target(base_url="http://127.0.0.1:8099", host="127.0.0.1")
    trace = engine.run(target, Objective(vuln_classes=(VulnClass.OTHER,), max_steps=10))

    confirmed = [f for f in trace.findings if f.verdict is Verdict.CONFIRMED]
    assert len(confirmed) == 1
    assert confirmed[0].vuln_class is VulnClass.OTHER
    assert "bypass" in confirmed[0].title.lower()


def test_scope_guard_refuses_non_loopback(monkeypatch, tmp_path: Path) -> None:
    # _invoke_cai must never be reached for an out-of-scope host.
    def _boom(self, prompt, workdir):  # pragma: no cover - must not run
        raise AssertionError("engine ran against an out-of-scope target")

    monkeypatch.setattr(CaiRedEngine, "_invoke_cai", _boom)
    engine = CaiRedEngine()
    target = Target(base_url="http://10.0.0.5:9000/x", host="10.0.0.5")
    objective = Objective(vuln_classes=(VulnClass.SQLI,))
    with pytest.raises(ScopeError):
        engine.run(target, objective)


def test_module_imports_without_cai() -> None:
    # cai-framework is NOT installed in the test env; importing the engine (and
    # reloading it) must still work because nothing from cai is imported eagerly.
    mod = importlib.import_module("ares.red.cai_engine")
    importlib.reload(mod)
    assert hasattr(mod, "CaiRedEngine")
    with pytest.raises(ImportError):
        importlib.import_module("cai")
