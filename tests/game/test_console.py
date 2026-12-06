"""R08 console: journal-driven UI events that keep the status axes distinct (§15.1)."""

from __future__ import annotations

from pathlib import Path

from ares.game.console import project_events, usage_event
from ares.game.journal import Journal


def _journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "game.jsonl", "run1")


def _by_type(evts: list[dict], etype: str) -> list[dict]:
    return [e for e in evts if e.get("type") == etype]


def test_finding_detail_projects_a_live_finding_event(tmp_path: Path) -> None:
    # The live loop journals finding_detail so the console's graph/Finding card show
    # the REAL discovered finding (not just the mock). Verdict stays needs_validation.
    j = _journal(tmp_path)
    j.record_event("finding_detail", payload={
        "id": "R-005", "title": "alg=none bypass", "vuln_class": "other",
        "severity": "critical", "target": "http://127.0.0.1:8083"})
    findings = _by_type(project_events(j), "finding")
    assert findings and findings[0]["id"] == "R-005"
    assert findings[0]["vuln_class"] == "other" and findings[0]["severity"] == "critical"
    assert findings[0]["verdict"] == "needs_validation"  # never "confirmed" without proof


def test_unknown_vuln_class_falls_back_to_other(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("finding_detail", payload={"id": "R-1", "title": "x", "vuln_class": "xss"})
    assert _by_type(project_events(j), "finding")[0]["vuln_class"] == "other"


def test_review_accepted_is_projected_but_never_as_verified(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("planner_review", payload={"subject": "finding", "record_id": "F1",
                                              "decision": "accept_for_blue", "accepted": True})
    events = project_events(j)
    loop = _by_type(events, "loop_state")
    assert loop and loop[0]["finding_id"] == "F1"
    note = loop[0]["note"]
    assert "accept_for_blue" in note
    assert "NOT independently verified" in note  # review acceptance is not confirmation
    assert "verified" not in note.replace("NOT independently verified", "")


def test_cai_run_lights_the_red_agent_and_settles_it(tmp_path: Path) -> None:
    # The sandboxed CAI Red adapter journals cai_run; the console must show the Red
    # agent as active during the (long, one-shot) phase and settle it on the result.
    j = _journal(tmp_path)
    it = j.record_intent("cai_run", payload={"target_host": "127.0.0.1"}, detail="discovery")
    j.record_result(it.entry_id, "ok", payload={"findings": 2, "steps": 41})
    events = project_events(j)
    statuses = _by_type(events, "agent_status")
    assert any(e["agent"] == "red" and e["status"] == "thinking" for e in statuses)
    assert any(e["agent"] == "red" and e["status"] == "done" for e in statuses)
    # Native claim only — the projection must not call CAI's findings a confirmation.
    assert all("confirmed" not in (e.get("text") or "").lower()
               for e in _by_type(events, "log"))


def test_review_selected_is_labelled_working_source_not_a_verified_fix(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("review_selected", payload={"candidate_id": "cand-1", "finding_id": "F1",
                                               "accepted_commit": "a" * 40,
                                               "verification_status": "not_evaluated"})
    events = project_events(j)
    loop = _by_type(events, "loop_state")
    assert loop and loop[0]["phase"] == "closed"
    assert "NOT a verified or secure repair" in loop[0]["note"]
    handoff = _by_type(events, "handoff")
    assert handoff and handoff[0]["to"] == "orchestrator"
    assert "not_evaluated" in handoff[0]["directive"]


def test_native_challenge_result_is_not_called_an_ares_confirmation(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("candidate_challenge", payload={"candidate_id": "cand-1", "finding_id": "F1",
                                                   "task_id": "R1", "findings": 0,
                                                   "turn_complete": True})
    events = project_events(j)
    loop = _by_type(events, "loop_state")
    assert loop and loop[0]["phase"] == "retest"
    assert "not an ARES confirmation" in loop[0]["note"]


def test_build_result_is_projected_from_the_settled_intent(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    intent = j.record_intent("candidate_build", payload={"candidate_id": "cand-1",
                                                         "source_commit": "a" * 40})
    j.record_result(intent.entry_id, "failed",
                    payload={"candidate_id": "cand-1", "deployment_id": "dep-x", "ok": False})
    events = project_events(j)
    loop = _by_type(events, "loop_state")
    # The RESULT carries no action of its own; the projection resolves it from the intent.
    assert any("candidate build FAILED" in e["note"] for e in loop)


def test_blue_repair_launch_emits_a_handoff_and_patch_phase(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_intent("blue_remediate", payload={"finding_id": "F1", "attempt": 1})
    events = project_events(j)
    handoff = _by_type(events, "handoff")
    assert handoff and handoff[0]["to"] == "blue"
    assert any(e["type"] == "loop_state" and e["phase"] == "patch" for e in events)


def test_candidate_projection_keeps_generated_and_selected_distinct(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("blue_candidate", payload={
        "candidate_id": "cand-1", "finding_id": "F1", "parent_commit": "a" * 40,
    })
    j.record_event("review_selected", payload={
        "candidate_id": "cand-1", "finding_id": "F1", "accepted_commit": "b" * 40,
    })
    candidates = _by_type(project_events(j), "candidate")
    assert [event["stage"] for event in candidates] == ["generated", "review_selected"]
    assert candidates[0]["source_commit"] == "a" * 40
    assert candidates[-1]["selected_commit"] == "b" * 40
    assert all(event.get("verification") != "confirmed" for event in candidates)


def test_projection_is_deterministic_and_replayable(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_event("planner_review", payload={"subject": "finding", "record_id": "F1",
                                              "decision": "hold", "accepted": False})
    j.record_event("finding_outcome", payload={"finding_id": "F1", "decision": "hold",
                                               "accepted": False})
    first = project_events(j)
    second = project_events(j)
    assert first == second  # same journal -> same events (reconnect restores state)


def test_usage_event_keeps_tokens_and_non_token_steps_apart(tmp_path: Path) -> None:
    evt = usage_event({"blue_tokens": "1500", "candidate_builds": "2", "clarifications": "1"})
    assert evt["type"] == "usage"
    assert evt["tokens_in"] == 1500  # only *_tokens resources feed the token counter
    assert evt["cost_usd"] == 0.0  # dollars are never inferred from tokens
    assert evt["steps"] == 3  # builds + clarifications counted as steps, not billed as tokens
