"""Offline tests for ``ares run-red`` — specifically that ``--live`` drives the
engine THROUGH the orchestrator (``run_red_live``), not around it.

This is the regression guard for the "stale/decorative wiring" bug: the CLI used
to call ``engine.run()`` directly, bypassing the orchestrator's scope gate and
event stream. These tests fail if that bypass ever comes back. A fake engine is
injected (via ``build_red_engine``), so nothing offensive runs and no target is
touched; the scope guard refuses an out-of-scope target before any engine.
"""

from __future__ import annotations

import argparse

import ares.app.engines as engines
from ares.cli import _cmd_run_red
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target


class _FakeRedEngine:
    def __init__(self) -> None:
        self.ran = False

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        self.ran = True
        steps = [
            Step(index=0, thought="probe", action="exploit_sqli(url=...)",
                 observation="INJECTABLE: yes\nDUMPED: 3 rows"),
        ]
        findings = [
            Finding(
                id="R-001", title="SQLi confirmed by data extraction",
                vuln_class=VulnClass.SQLI, target=target.base_url, severity="high",
                verdict=Verdict.CONFIRMED,
                poc=ProofOfConcept(
                    reproduction_vector="exploit_sqli(url=...)",
                    observed_side_effect="DUMPED: 3 rows", tool="exploit_sqli"),
            ),
        ]
        return AttackTrace(target=target, objective=objective, steps=steps, findings=findings)


def _args(target: str, live: bool) -> argparse.Namespace:
    return argparse.Namespace(target=target, vuln_class=["sqli"], max_steps=5, live=live)


def test_live_routes_through_orchestrator_and_streams(monkeypatch, capsys) -> None:
    engine = _FakeRedEngine()
    monkeypatch.setattr(engines, "build_red_engine", lambda: engine)

    rc = _cmd_run_red(_args("http://127.0.0.1:8099", live=True))

    assert rc == 0
    assert engine.ran is True  # the engine actually ran
    out = capsys.readouterr().out
    # Markers that ONLY the orchestrator path (run_red_live streaming) produces:
    assert "[scope] ALLOW" in out          # scope_decision event, streamed
    assert "[red #0]" in out               # step event, streamed live
    assert "[FINDING] CONFIRMED" in out     # finding event, streamed
    assert "[loop] exploit" in out          # confirmed -> loop_state(exploit)


def test_live_refuses_out_of_scope_before_engine(monkeypatch, capsys) -> None:
    engine = _FakeRedEngine()
    monkeypatch.setattr(engines, "build_red_engine", lambda: engine)

    rc = _cmd_run_red(_args("http://evil.example.com", live=True))

    assert rc == 2                 # DENIED exit code
    assert engine.ran is False     # engine never ran on an out-of-scope target


def test_dry_run_makes_no_engine(monkeypatch, capsys) -> None:
    def _boom() -> None:  # pragma: no cover - must never be called
        raise AssertionError("dry-run must not build an engine")

    monkeypatch.setattr(engines, "build_red_engine", _boom)
    rc = _cmd_run_red(_args("http://127.0.0.1:8099", live=False))
    assert rc == 0
    assert "[dry-run]" in capsys.readouterr().out
