"""Offline tests for the Validator concurrency fixes in ``run_red_live`` / ``stop_blue``.

A fake engine, no docker/network/model. These lock in three fixes:

1. a late progress callback (the engine's daemon tailer can fire after a run has closed, or
   into the next run) is IGNORED - it never emits a stray ``step``;
2. ``stop_blue`` captures Blue's configured base cap BEFORE zeroing, so a Stop during the
   first Red run does not pin Blue's cap at $0 for every later run;
3. (covered in tests/red) the Red engine clears its abort flag at the end of ``run``.
"""

from __future__ import annotations

import asyncio
from queue import Empty

from ares.app.engines import OfflineBlueEngine
from ares.app.events import EventBroadcaster
from ares.app.orchestrator import Orchestrator
from ares.findings import VulnClass
from ares.red.engine import AttackTrace, Objective, Step, Target

TARGET = Target(base_url="http://127.0.0.1:8099", host="127.0.0.1")


def _drain(q: asyncio.Queue) -> list[dict]:
    out: list[dict] = []
    while True:
        try:
            out.append(q.get_nowait())
        except (asyncio.QueueEmpty, Empty):
            break
    return out


class _LateRed:
    """Reports one step through progress, then lets the test fire a LATE step after close."""

    def __init__(self) -> None:
        self.callback = None
        self.last_real = None  # the real _on_progress, kept even after set_progress(None)

    def set_progress(self, callback) -> None:  # noqa: ANN001
        self.callback = callback
        if callback is not None:  # the daemon tailer captures the live callback and keeps it
            self.last_real = callback

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        if self.callback:  # a normal, in-run step (worker thread, like the real tailer)
            self.callback(Step(index=0, thought="t", action="a", observation="o"))
        return AttackTrace(target=target, objective=objective,
                           steps=[Step(index=0, thought="t", action="a", observation="o")],
                           findings=[])


def test_a_late_progress_step_after_the_run_closed_is_ignored() -> None:
    async def go() -> list[dict]:
        engine = _LateRed()
        orch = Orchestrator(broadcaster=EventBroadcaster(), red_engine=engine,
                            blue_engine=OfflineBlueEngine())
        q = orch.broadcaster.subscribe()
        await orch.run_red_live(TARGET, Objective(vuln_classes=(VulnClass.SQLI,)))
        # The engine's tailer fires a step AFTER the run has closed (set_progress(None) +
        # the `closed` flag). It must not reach the console.
        engine.last_real(Step(index=99, thought="late", action="late()", observation="late"))
        await asyncio.sleep(0.05)
        return _drain(q)

    events = asyncio.run(go())
    indices = [e["index"] for e in events if e["type"] == "step"]
    assert 0 in indices and 99 not in indices


class _Meter:
    def __init__(self, cap: float | None) -> None:
        self.cap_usd = cap
        self.spent_usd = 0.0
        self.tokens_in = 0
        self.tokens_out = 0


class _BlueWithMeter:
    def __init__(self, cap: float | None) -> None:
        self.meter = _Meter(cap)
        self.source_dir = None


def test_stop_blue_captures_the_base_cap_before_zeroing() -> None:
    orch = Orchestrator(broadcaster=EventBroadcaster(), blue_engine=_BlueWithMeter(0.75))
    # Stop lands during the FIRST Red run, before any _apply_blue_cap call.
    orch.stop_blue()
    assert orch.blue_engine.meter.cap_usd == 0.0        # the next Blue call refuses
    assert orch._blue_base_known and orch._blue_base_cap == 0.75  # base captured, not the zero

    # The NEXT run derives Blue's cap from the configured base, never from the zeroed value.
    orch._apply_blue_cap(None)
    assert orch.blue_engine.meter.cap_usd == 0.75
