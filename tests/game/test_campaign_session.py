"""R09 live bridge: start/pause/resume/stop address the real campaign (§15.3)."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from ares.app.campaign_session import CampaignSession, ThreadingControl
from ares.app.events import Event
from ares.game.driver import CampaignStopped
from ares.game.journal import Journal


def _journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "game.jsonl", "run1")


def _review_event(journal: Journal, fid: str, decision: str = "accept_for_blue") -> None:
    journal.record_event("planner_review", payload={"subject": "finding", "record_id": fid,
                                                    "decision": decision, "accepted": True})


# -- ThreadingControl is the real cooperative control -----------------------
def test_control_blocks_while_paused_and_releases_on_resume() -> None:
    control = ThreadingControl()
    control.pause()
    released = threading.Event()

    def worker() -> None:
        control.checkpoint("cp")  # blocks until resume
        released.set()

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    assert not released.wait(0.1)  # still blocked
    assert control.paused_at == "cp"  # acknowledged where it is blocked
    control.resume()
    assert released.wait(1.0)
    assert control.paused_at is None


def test_control_stop_raises_campaign_stopped() -> None:
    control = ThreadingControl()
    control.stop()
    with pytest.raises(CampaignStopped):
        control.checkpoint("cp")


# -- the session bridges the journal to the console -------------------------
async def _run(session: CampaignSession, run_fn, *, timeout: float = 5.0) -> list[Event]:
    captured: list[Event] = []
    q = session.broadcaster.subscribe()

    async def drain() -> None:
        while True:
            captured.append(await q.get())

    task = asyncio.create_task(drain())
    await session.start(run_fn)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while (session.running or not session.started) and loop.time() < deadline:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)  # let the pump drain the tail
    await session.aclose()
    task.cancel()
    return captured


def test_session_streams_journal_events_and_finishes(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    session = CampaignSession(journal, mode="live", poll_s=0.01)

    def run_fn() -> None:
        for i in range(2):
            _review_event(journal, f"F{i}")
            session.control.checkpoint(f"cp{i}")

    captured = asyncio.run(_run(session, run_fn))
    loops = [e for e in captured if e.get("type") == "loop_state"]
    assert len(loops) == 2
    assert all("NOT independently verified" in e["note"] for e in loops)
    # Ended honestly as done.
    assert any(e.get("type") == "run_state" and e["state"] == "done" for e in captured)
    # Reconnect snapshot replays the same journal-derived history.
    snap_loops = [e for e in session.emitted_events() if e.get("type") == "loop_state"]
    assert len(snap_loops) == 2


def test_session_mode_indicator_travels_on_run_state(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    session = CampaignSession(journal, mode="recorded", poll_s=0.01, model="m")

    captured = asyncio.run(_run(session, lambda: None))
    states = [e for e in captured if e.get("type") == "run_state"]
    assert states and all("[recorded]" in e["model"] for e in states)


def test_pause_is_acknowledged_only_when_the_driver_actually_blocks(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    session = CampaignSession(journal, mode="live", poll_s=0.01)
    go = threading.Event()

    def run_fn() -> None:
        go.wait(5.0)
        _review_event(journal, "F0")
        session.control.checkpoint("cp0")  # will block because we pause before releasing go
        journal.record_event("review_selected", payload={"candidate_id": "c1", "finding_id": "F0",
                                                         "accepted_commit": "a" * 40,
                                                         "verification_status": "not_evaluated"})

    async def drive() -> list[Event]:
        captured: list[Event] = []
        q = session.broadcaster.subscribe()

        async def drain() -> None:
            while True:
                captured.append(await q.get())

        task = asyncio.create_task(drain())
        await session.start(run_fn)
        await session.pause()  # requested before the worker proceeds
        go.set()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        while session.control.paused_at is None and loop.time() < deadline:
            await asyncio.sleep(0.01)
        assert session.run_state_value() == "paused"  # acknowledged, not optimistic
        await session.resume()
        while session.running and loop.time() < deadline:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        await session.aclose()
        task.cancel()
        return captured

    captured = asyncio.run(drive())
    # It resumed and ran to completion, emitting both the review and the selection.
    assert any(e.get("type") == "loop_state" and e.get("phase") == "closed" for e in captured)
    assert any(e.get("type") == "run_state" and e["state"] == "done" for e in captured)


def test_stop_ends_the_campaign_without_the_rest_of_the_work(tmp_path: Path) -> None:
    journal = _journal(tmp_path)
    session = CampaignSession(journal, mode="live", poll_s=0.01)
    go = threading.Event()
    did_second = threading.Event()

    def run_fn() -> None:
        _review_event(journal, "F0")
        go.wait(5.0)
        session.control.checkpoint("cp0")  # raises CampaignStopped after stop()
        did_second.set()  # must NOT run
        _review_event(journal, "F1")

    async def drive() -> None:
        await session.start(run_fn)
        await session.stop()
        go.set()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        while session.running and loop.time() < deadline:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        await session.aclose()

    asyncio.run(drive())
    assert not did_second.is_set()  # the stop was honoured at the checkpoint
