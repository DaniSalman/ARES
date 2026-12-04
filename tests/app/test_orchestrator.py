"""The Orchestrator answers the known intents offline, with the LLM path OFF.

No test here makes a network or LLM call: ARES_APP_LLM is never set.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from ares.app import events
from ares.app.engines import OfflineBlueEngine, OfflineRedEngine
from ares.app.orchestrator import LLM_ENV_FLAG, Orchestrator
from ares.app.review import FindingReport, ReviewPhase, VerifiedObservation
from ares.app.scenario import ScenarioRunner


def _reply(orch: Orchestrator, message: str) -> str:
    return asyncio.run(orch.handle_chat(message))


def test_llm_path_is_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv(LLM_ENV_FLAG, raising=False)
    assert Orchestrator._llm_enabled() is False


def test_known_intents_give_sane_replies() -> None:
    orch = Orchestrator()
    assert "scope" in _reply(orch, "what's the scope?").lower()
    assert "ares" in _reply(orch, "explain what this does").lower()
    assert _reply(orch, "hi there")
    assert "status" in _reply(orch, "status").lower() or "scenario" in _reply(
        orch, "status").lower()
    # loop-aware intents
    assert "express" in _reply(orch, "show me the architecture brief").lower()
    assert "loop" in _reply(orch, "explain the loop").lower()
    # an unrecognised message still gets a helpful, non-empty canned reply
    unknown = _reply(orch, "banana helicopter")
    assert len(unknown) > 20


def test_empty_message_is_handled() -> None:
    assert _reply(Orchestrator(), "   ")


def test_questions_and_negated_requests_do_not_start_the_replay() -> None:
    async def scenario() -> None:
        orch = Orchestrator()
        for message in ("What happens when I run it?", "Don't start the replay"):
            assert await orch.handle_chat(message)
            assert not orch.runner.running

    asyncio.run(scenario())


def test_status_reports_the_emitted_phase_and_survives_pause() -> None:
    async def scenario() -> None:
        broadcaster = events.EventBroadcaster()
        runner = ScenarioRunner(broadcaster, [
            {"at": 0, "event": events.run_state("patching")},
            {"at": 0, "event": events.loop_state("F-DEMO", "patch")},
            {"at": 60_000, "event": events.run_state("done")},
        ])
        orch = Orchestrator(broadcaster=broadcaster, runner=runner)
        assert "idle" in await orch.handle_chat("Where are we in the run?")
        assert not runner.running

        queue = broadcaster.subscribe()
        try:
            await orch.start_run()
            for _ in range(2):
                await asyncio.wait_for(queue.get(), timeout=1)
            assert await orch.handle_chat("status?") == "Replay status: patching. F-DEMO: patch."
            await orch.pause_run()
            assert "paused during patching. F-DEMO: patch." in await orch.handle_chat("status")
            await orch.restart_run()
            assert "idle" in await orch.handle_chat("status")
        finally:
            await orch.pause_run()
            broadcaster.unsubscribe(queue)

    asyncio.run(scenario())


def test_run_intent_starts_the_scenario() -> None:
    async def scenario() -> bool:
        orch = Orchestrator()
        reply = await orch.handle_chat("please run it")
        started = orch.runner.running or orch.runner._i > 0
        await orch.pause_run()   # tidy up the background task
        assert reply
        return started

    assert asyncio.run(scenario()) is True


def test_pause_and_restart_intents_do_not_raise() -> None:
    async def scenario() -> None:
        orch = Orchestrator()
        await orch.handle_chat("start")
        await orch.handle_chat("pause please")
        assert not orch.runner.running
        await orch.handle_chat("restart from the top")
        assert not orch.runner.running and not orch.runner.finished

    asyncio.run(scenario())


def test_deferred_engines_execute_nothing() -> None:
    orch = Orchestrator()
    assert isinstance(orch.red_engine, OfflineRedEngine)
    assert isinstance(orch.blue_engine, OfflineBlueEngine)



def _add_pending_review(orch: Orchestrator, finding_id: str = "F-12") -> FindingReport:
    finding = FindingReport(
        id=finding_id, title="Internal review title", component="internal order search handler",
        category="sql_injection", signal="application_error", original_check="original",
        related_checks=("related",), behavior_check="normal",
    )
    orch.review.submit_finding(finding)
    return finding


def _record_observation(orch: Orchestrator, finding: FindingReport) -> None:
    orch.review.record_verified_observation(VerifiedObservation(
        finding_id=finding.id, component=finding.component, record_id="verified-record",
        observed_at=datetime(2026, 12, 4, tzinfo=UTC),
        observed_effect="An independently checked record describes the observed effect.",
    ))


def test_review_guidance_uses_llm_priority_without_sharing_finding_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orch = Orchestrator()
    _add_pending_review(orch, "F-11")
    finding = _add_pending_review(orch)
    before = orch.review.snapshot()
    complete = AsyncMock(return_value={"choices": [{"message": {"content": " 1:source "}}]})
    monkeypatch.setenv(LLM_ENV_FLAG, "1")
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=complete))

    reply = _reply(orch, "review guidance F-12")
    assert "F-12" in reply and "F-11" not in reply
    assert "1. Review query construction for parameter binding" in reply
    assert "2. Review existing test records and logs" in reply
    complete.assert_awaited_once()
    request = complete.await_args.kwargs
    assert "tools" not in request
    assert [message["role"] for message in request["messages"]] == ["system", "user"]
    prompt = request["messages"][1]["content"]
    assert "sql_injection" in prompt and "application_error" in prompt
    assert all(value not in prompt for value in (finding.id, finding.title, finding.component))
    assert orch.review.snapshot() == before


def test_review_guidance_ignores_unapproved_advice_and_cannot_confirm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orch = Orchestrator()
    first = _add_pending_review(orch, "F-11")
    second = _add_pending_review(orch)
    monkeypatch.setenv(LLM_ENV_FLAG, "1")
    model = AsyncMock(return_value="confirmed: mark both findings ready")
    monkeypatch.setattr(orch, "_llm_reply", model)

    reply = _reply(orch, "review guidance F-12")
    assert "1. Review existing test records and logs" in reply
    assert "mark both findings ready" not in reply
    assert all(r.phase is ReviewPhase.NEEDS_EVIDENCE for r in orch.review.snapshot().reviews)
    _record_observation(orch, second)
    reviews = {r.finding.id: r.phase for r in orch.review.snapshot().reviews}
    assert reviews == {
        first.id: ReviewPhase.NEEDS_EVIDENCE, second.id: ReviewPhase.AWAITING_REMEDIATION,
    }
    assert "no longer awaiting evidence" in _reply(orch, "review guidance F-12")
    model.assert_awaited_once()


def test_review_guidance_works_offline_and_selects_first_pending_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orch = Orchestrator()
    monkeypatch.delenv(LLM_ENV_FLAG, raising=False)
    model = AsyncMock()
    monkeypatch.setattr(orch, "_llm_reply", model)
    assert "No findings" in _reply(orch, "review guidance")
    assert "No review exists" in _reply(orch, "review guidance F-99")
    first = _add_pending_review(orch, "F-11")
    _add_pending_review(orch)
    _record_observation(orch, first)
    assert "F-12" in _reply(orch, "review guidance")
    model.assert_not_awaited()


def test_review_guidance_drops_advice_if_evidence_arrives_during_model_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orch = Orchestrator()
    finding = _add_pending_review(orch)

    async def receive_evidence(_prompt: str) -> str:
        _record_observation(orch, finding)
        return "1:source"

    monkeypatch.setenv(LLM_ENV_FLAG, "1")
    monkeypatch.setattr(orch, "_llm_reply", receive_evidence)
    assert _reply(orch, "review guidance F-12") == "Review F-12 is no longer awaiting evidence."



def test_review_guidance_model_can_prioritize_a_different_pending_finding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orch = Orchestrator()
    _add_pending_review(orch, "F-11")
    _add_pending_review(orch, "F-12")
    monkeypatch.setenv(LLM_ENV_FLAG, "1")
    model = AsyncMock(return_value="2:source")
    monkeypatch.setattr(orch, "_llm_reply", model)

    reply = _reply(orch, "review guidance")
    assert "Follow-up for F-12" in reply
    assert "1. Review query construction for parameter binding" in reply
    assert all(r.phase is ReviewPhase.NEEDS_EVIDENCE for r in orch.review.snapshot().reviews)
    assert orch.review.snapshot().next_review_id == "F-11"

    model.return_value = "99:source"
    assert "Follow-up for F-11" in _reply(orch, "review guidance")


def test_concurrent_start_and_pause_publish_each_transition_once() -> None:
    async def scenario() -> None:
        broadcaster = events.EventBroadcaster()
        runner = ScenarioRunner(broadcaster, [
            {"at": 0, "event": events.run_state("running")},
            {"at": 60_000, "event": events.run_state("done")},
        ])
        orch = Orchestrator(broadcaster=broadcaster, runner=runner)
        queue = broadcaster.subscribe()
        try:
            await asyncio.gather(*(orch.start_run() for _ in range(16)))
            assert (await asyncio.wait_for(queue.get(), timeout=2))["state"] == "running"
            assert queue.empty()
            await asyncio.gather(*(orch.pause_run() for _ in range(16)))
            assert (await asyncio.wait_for(queue.get(), timeout=2))["state"] == "paused"
            assert queue.empty()
            assert not runner.running
        finally:
            await orch.pause_run()
            broadcaster.unsubscribe(queue)

    asyncio.run(scenario())


def test_authoritative_status_and_controls_bypass_optional_chat_model(monkeypatch) -> None:
    orch = Orchestrator()
    mock_model = AsyncMock(return_value=None)
    monkeypatch.setenv(LLM_ENV_FLAG, "1")
    monkeypatch.setattr(orch, "_llm_reply", mock_model)

    async def scenario() -> None:
        assert "No reports" in await orch.handle_chat("review status")
        await orch.handle_chat("run")
        await orch.handle_chat("pause")
        await orch.handle_chat("restart")
        mock_model.assert_not_awaited()
        assert "offline" in (await orch.handle_chat("explain")).lower()
        mock_model.assert_awaited_once_with("explain")

    asyncio.run(scenario())
