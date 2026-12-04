"""Offline tests for the orchestrator↔Red-engine wiring (``run_red_live``).

These prove the orchestrator actually INVOKES the Red engine and streams its
trajectory + findings as console events — with a fake engine, so nothing
offensive runs and no target is touched. The scope guard is exercised on both
the allow and deny paths.
"""

from __future__ import annotations

import asyncio
from queue import Empty

import pytest

from ares.app.events import EventBroadcaster
from ares.app.orchestrator import Orchestrator
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target
from ares.scope import ScopeError


class _FakeRedEngine:
    """A RedEngine that returns a canned trace (records whether it ran)."""

    def __init__(self, trace: AttackTrace) -> None:
        self._trace = trace
        self.ran = False

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        self.ran = True
        return self._trace


def _canned_trace(target: Target, objective: Objective) -> AttackTrace:
    steps = [
        Step(index=0, thought="probe search param", action="exploit_sqli(url=...)",
             observation="INJECTABLE: yes\nDUMPED: 3 rows\nSAMPLE: [users] id,email => 1,a@b.c"),
    ]
    findings = [
        Finding(
            id="R-001", title="SQL injection confirmed by data extraction",
            vuln_class=VulnClass.SQLI, target=target.base_url, severity="high",
            verdict=Verdict.CONFIRMED,
            poc=ProofOfConcept(
                reproduction_vector="exploit_sqli(url=...)",
                observed_side_effect="DUMPED: 3 rows with SAMPLE",
                tool="exploit_sqli"),
        ),
        Finding(
            id="R-002", title="Possible issue (unconfirmed)",
            vuln_class=VulnClass.OTHER, target=target.base_url,
            verdict=Verdict.NEEDS_VALIDATION),
    ]
    return AttackTrace(target=target, objective=objective, steps=steps, findings=findings)


def _drain(q: asyncio.Queue) -> list[dict]:
    out: list[dict] = []
    while True:
        try:
            out.append(q.get_nowait())
        except (asyncio.QueueEmpty, Empty):
            break
    return out


def test_run_red_live_streams_steps_and_findings() -> None:
    async def go() -> tuple[AttackTrace, list[dict]]:
        target = Target(base_url="http://127.0.0.1:8099", host="127.0.0.1")
        objective = Objective(vuln_classes=(VulnClass.SQLI,))
        engine = _FakeRedEngine(_canned_trace(target, objective))
        orch = Orchestrator(broadcaster=EventBroadcaster(), red_engine=engine)
        q = orch.broadcaster.subscribe()
        result = await orch.run_red_live(target, objective)
        assert engine.ran
        return result, _drain(q)

    result, events = asyncio.run(go())
    types = [e["type"] for e in events]

    assert any(e["type"] == "scope_decision" and e["decision"] == "allow" for e in events)
    assert any(e["type"] == "run_state" and e["state"] == "running" for e in events)
    assert types.count("step") == 1
    findings = [e for e in events if e["type"] == "finding"]
    assert len(findings) == 2
    assert any(f["verdict"] == "confirmed" for f in findings)
    # A confirmed finding drives a loop_state (exploit phase) event.
    assert any(e["type"] == "loop_state" for e in events)
    assert any(e["type"] == "run_state" and e["state"] == "done" for e in events)
    assert len(result.findings) == 2


def test_run_red_live_denies_out_of_scope_without_running_engine() -> None:
    async def go() -> tuple[list[dict], bool]:
        target = Target(base_url="http://evil.example.com", host="evil.example.com")
        objective = Objective(vuln_classes=(VulnClass.SQLI,))
        engine = _FakeRedEngine(_canned_trace(target, objective))
        orch = Orchestrator(broadcaster=EventBroadcaster(), red_engine=engine)
        q = orch.broadcaster.subscribe()
        with pytest.raises(ScopeError):
            await orch.run_red_live(target, objective)
        return _drain(q), engine.ran

    events, ran = asyncio.run(go())
    assert any(e["type"] == "scope_decision" and e["decision"] == "deny" for e in events)
    # The engine must never run on an out-of-scope target.
    assert ran is False
    assert not any(e["type"] in ("step", "finding") for e in events)
