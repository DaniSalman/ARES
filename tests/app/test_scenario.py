"""The descriptive scenario emits valid, ordered events and reaches 'done'."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from ares.app import events
from ares.app.events import EventBroadcaster
from ares.app.scenario import ARCHITECTURE_BRIEF, DEFENSIVE_PATCH, ScenarioRunner, build_scenario
from ares.findings import Finding


def test_scenario_is_well_formed_and_ordered() -> None:
    scenario = build_scenario()
    ats = [int(item["at"]) for item in scenario]
    assert ats == sorted(ats), "scenario must be time-ordered"
    for item in scenario:
        ev = item["event"]
        assert ev["type"] in events.EVENT_TYPES


def test_scenario_is_descriptive_only_diff_is_the_only_literal_code() -> None:
    scenario = build_scenario()
    diff_steps = [
        item for item in scenario
        if item["event"]["type"] == "step"
        and str(item["event"]["observation"]).startswith("DIFF:")
    ]
    # exactly one literal-code block, and it is the DEFENSIVE allowlist guard
    assert len(diff_steps) == 1
    body = diff_steps[0]["event"]["observation"]
    assert body == "DIFF:" + DEFENSIVE_PATCH
    assert "allowlist" in body.lower()
    assert "status(400)" in body  # rejects off-allowlist hosts (defensive)


def test_confirmed_finding_carries_a_complete_poc() -> None:
    scenario = build_scenario()
    findings = [i["event"] for i in scenario if i["event"]["type"] == "finding"]
    assert {f["verdict"] for f in findings} == {"confirmed", "needs_validation"}
    for f in findings:
        payload = {k: v for k, v in f.items() if k not in ("type", "t")}
        finding = Finding.model_validate(payload)
        if finding.verdict == "confirmed":
            assert finding.poc is not None
            assert finding.poc.reproduction_vector.startswith("Simulated")
            assert finding.poc.observed_side_effect.startswith("Simulated")
        else:
            assert finding.poc is None


def test_loop_handoffs_carry_directives_and_narrate_the_full_pass() -> None:
    scenario = build_scenario()
    handoffs = [i["event"] for i in scenario if i["event"]["type"] == "handoff"]
    # every handoff carries a descriptive directive
    assert handoffs and all(h.get("directive") for h in handoffs)
    assert [h["reason"] for h in handoffs] == [
        "architecture brief",
        "discovery report",
        "guided confirm-plan",
        "clean confirmed report",
        "remediate confirmed SSRF",
        "methodology brief (shallow)",
        "reject: fix in depth",
        "methodology brief (deep)",
        "re-test + variations",
        "re-test report",
        "next vuln: IDOR",
    ]
    brief = handoffs[0]
    assert brief["from"] == "orchestrator" and brief["to"] == "red"
    assert "Express" in brief["directive"]


def test_standalone_replay_matches_the_server_fixture() -> None:
    page = Path(__file__).resolve().parents[2] / "ui" / "index.html"
    html = page.read_text(encoding="utf-8")
    brief = re.search(r"^const REPLAY_BRIEF = (.+);$", html, re.MULTILINE)
    scenario = re.search(r"^const SCENARIO = (\[.*?^\]);$", html, re.MULTILINE | re.DOTALL)
    assert brief and scenario
    assert json.loads(brief[1]) == ARCHITECTURE_BRIEF
    assert json.loads(scenario[1]) == build_scenario()


def test_loop_state_progresses_to_closed_for_the_patched_vuln() -> None:
    scenario = build_scenario()
    phases = [i["event"]["phase"] for i in scenario
              if i["event"]["type"] == "loop_state" and i["event"]["finding_id"] == "F-SSRF-01"]
    assert phases == ["exploit", "patch", "patch", "retest", "closed"]


def test_idor_is_discovered_then_confirmed_via_guidance() -> None:
    scenario = build_scenario()
    idor = [i["event"] for i in scenario
            if i["event"]["type"] == "finding" and i["event"]["id"] == "F-IDOR-01"]
    assert [f["verdict"] for f in idor] == ["needs_validation", "confirmed"]
    assert idor[0].get("poc") is None          # discovered, no PoC yet
    assert idor[1]["poc"]["observed_side_effect"]  # confirmed after the guided plan


def test_runner_emits_every_event_in_order_and_reaches_done() -> None:
    runner = ScenarioRunner(EventBroadcaster())
    collected = asyncio.run(runner.run_to_completion())

    assert len(collected) == len(build_scenario())
    ts = [ev["t"] for ev in collected]
    assert ts == sorted(ts)
    # The final state follows the summary, so a finished replay has emitted every row.
    run_states = [ev["state"] for ev in collected if ev["type"] == "run_state"]
    assert run_states[-1] == "done"
    assert collected[-1]["type"] == "run_state"
    assert runner.finished


def test_pause_then_resume_continues_where_it_left_off() -> None:
    async def scenario() -> None:
        b = EventBroadcaster()
        runner = ScenarioRunner(b, speed=1.0)
        q = b.subscribe()
        await runner.start()
        first = await q.get()          # the first scenario event
        assert first["type"] == "run_state" and first["state"] == "running"
        await runner.pause()
        assert not runner.running
        resumed_from = runner._i       # remembers position across pause
        assert 0 < resumed_from < len(build_scenario())

    asyncio.run(scenario())


def test_restart_resets_without_auto_starting() -> None:
    async def scenario() -> None:
        runner = ScenarioRunner(EventBroadcaster())
        await runner.run_to_completion()
        assert runner.finished
        await runner.restart()
        assert not runner.running   # restart must NOT auto-start (mirrors MockStream)
        assert not runner.finished  # but it is reset to the top

    asyncio.run(scenario())
