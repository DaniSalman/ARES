"""The app event contract serializes to the shape the console expects."""

from __future__ import annotations

import asyncio
import json

from ares.app import events
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass


def test_event_types_are_the_ten_the_frontend_lists() -> None:
    # ``candidate`` was added for the operator console's Blue-candidate transitions
    # (journal-backed, never a verification claim); keep this in lockstep with
    # EVENT_TYPES and the frontend's ARES_EVENTS list.
    assert events.EVENT_TYPES == (
        "run_state", "agent_status", "handoff", "step",
        "scope_decision", "finding", "loop_state", "usage", "log", "candidate",
    )


def test_each_builder_sets_type_and_is_json_serializable() -> None:
    built = [
        events.run_state("running", engagement="e", target="t", model="m", t=1),
        events.agent_status("red", "thinking", activity="x", t=2),
        events.handoff("orchestrator", "red", "recon", t=3),
        events.step("red", 2, "th", "ac", "ob", t=4),
        events.scope_decision("red", "127.0.0.1", "deny", "rule", t=5),
        events.loop_state("F-1", "patch", note="n", t=6),
        events.usage(1, 2, 0.1, 3, 4, t=7),
        events.log("warn", "msg", agent="red", t=8),
    ]
    for ev in built:
        assert ev["type"] in events.EVENT_TYPES
        assert isinstance(ev["t"], int)
        json.dumps(ev)  # must round-trip to a JSON text frame


def test_handoff_uses_the_from_wire_key() -> None:
    ev = events.handoff("red", "blue", "re-test")
    assert ev["from"] == "red" and ev["to"] == "blue" and ev["reason"] == "re-test"
    assert "directive" not in ev  # optional, omitted when absent


def test_handoff_carries_an_optional_directive() -> None:
    ev = events.handoff("orchestrator", "red", "architecture brief",
                        directive="Node/Express app; JWT auth; no egress controls.")
    assert ev["directive"].startswith("Node/Express")


def test_clean_drops_none_options_but_keeps_type_and_t() -> None:
    ev = events.agent_status("blue", "idle", activity=None, t=0)
    assert "activity" not in ev
    assert ev["t"] == 0  # t==0 is kept, not treated as missing


def test_finding_event_mirrors_findings_finding_field_names() -> None:
    f = Finding(
        id="F-SSRF-01",
        title="SSRF",
        vuln_class=VulnClass.SSRF,
        target="http://127.0.0.1:3000",
        component="image-fetch",
        severity="high",
        verdict=Verdict.CONFIRMED,
        poc=ProofOfConcept(
            reproduction_vector="descriptive one-liner",
            observed_side_effect="callback observed",
            tool="ares.tooling",
        ),
        judge_reasoning="side effect observed; confirmed",
    )
    ev = events.finding_from_model(f, t=5)
    assert ev["type"] == "finding"
    # every schema field name appears on the wire (mirrors ares.findings.Finding)
    for field in Finding.model_fields:
        assert field in ev, f"missing finding field on the wire: {field}"
    # enums and nested poc are JSON scalars/objects, not Python objects
    assert ev["vuln_class"] == "ssrf"
    assert ev["verdict"] == "confirmed"
    assert ev["poc"]["observed_side_effect"] == "callback observed"
    json.dumps(ev)


def test_step_from_model_reuses_red_engine_step_fields() -> None:
    from ares.red.engine import Step

    s = Step(index=7, thought="t", action="a", observation="o")
    ev = events.step_from_model("red", s, t=9)
    assert ev == {
        "type": "step", "t": 9, "agent": "red",
        "index": 7, "thought": "t", "action": "a", "observation": "o",
    }


def test_broadcaster_fans_out_to_every_subscriber() -> None:
    async def scenario() -> tuple[dict, dict]:
        b = events.EventBroadcaster()
        q1, q2 = b.subscribe(), b.subscribe()
        assert b.client_count == 2
        await b.broadcast(events.log("info", "hello"))
        got1, got2 = await q1.get(), await q2.get()
        b.unsubscribe(q1)
        assert b.client_count == 1
        return got1, got2

    g1, g2 = asyncio.run(scenario())
    assert g1 == g2 and g1["text"] == "hello"
