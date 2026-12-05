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
