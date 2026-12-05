"""Wire the real review-first campaign to the operator console (R09, §15.3).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md``.

The console (``ui/index.html``) consumes a fixed event contract. R08 gave us
``ares.game.console.project_events`` — the committed journal projected into that
contract. This module is the live bridge the professor demo needs: it runs the
real :class:`~ares.game.driver.CampaignDriver` and streams its journal to every
connected console, with start/pause/resume/stop that address the **actual**
campaign, not a browser animation (§15.3).

How it stays honest:

* **Mode indicator.** Every session declares ``live`` / ``recorded`` /
  ``simulated`` and emits it on the ``run_state`` event, so a recording is never
  shown as a live run.
* **Requested vs acknowledged.** A pause is *requested* immediately (a ``log``
  line) but the ``run_state`` only goes to ``paused`` once the driver actually
  blocks at a controller-owned checkpoint — the acknowledged state, read back
  from the real control.
* **Journal-backed, replayable.** Events are a prefix-stable projection of the
  committed journal, so a reconnecting client replays the same history and a
  process restart does not clear it (§15.1). The bridge broadcasts only the new
  tail each tick.

The driver runs in a worker thread (it does blocking git/subprocess/HTTP work);
the bridge and broadcaster run on the event loop. Nothing here executes anything
offensive — it only observes a journal the controller already wrote.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import TYPE_CHECKING, Literal

from ares.app.events import Event, EventBroadcaster, RunStateValue, log, run_state
from ares.game.console import project_events
from ares.game.driver import CampaignStopped

if TYPE_CHECKING:
    from collections.abc import Callable

    from ares.game.evidence import EvidenceStore
    from ares.game.journal import Journal

RunMode = Literal["live", "recorded", "simulated"]


class ThreadingControl:
    """A thread-safe start/pause/resume/stop the driver cooperates with (§15.3).

    The driver calls :meth:`checkpoint` at its controller-owned checkpoints. It
    blocks there while paused and raises :class:`~ares.game.driver.CampaignStopped`
    when stopped. ``paused_at`` is the acknowledged truth — set only once the
    driver has actually blocked — so the UI can show acknowledged, not optimistic,
    state.
    """

    def __init__(self) -> None:
        self._resume = threading.Event()
        self._resume.set()  # start un-paused
        self._stop = threading.Event()
        self._paused_at: str | None = None

    def checkpoint(self, label: str) -> None:
        if self._stop.is_set():
            raise CampaignStopped(label)
        if not self._resume.is_set():
            self._paused_at = label  # acknowledged: the driver is now blocked here
            self._resume.wait()
            self._paused_at = None
            if self._stop.is_set():
                raise CampaignStopped(label)

    def pause(self) -> None:
        self._resume.clear()

    def resume(self) -> None:
        self._resume.set()

    def stop(self) -> None:
        self._stop.set()
        self._resume.set()  # unblock any waiting checkpoint so it can raise

    @property
    def pause_requested(self) -> bool:
        return not self._resume.is_set()

    @property
    def paused_at(self) -> str | None:
        return self._paused_at

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()


class CampaignSession:
    """Runs a real campaign and bridges its journal to the console (§15.3)."""

    def __init__(
        self,
        journal: Journal,
        *,
        mode: RunMode = "live",
        broadcaster: EventBroadcaster | None = None,
        artex_base_url: str | None = None,
        engagement: str | None = None,
        target: str | None = None,
        model: str | None = None,
        red_backend: str | None = None,
        evidence: EvidenceStore | None = None,
        poll_s: float = 0.1,
    ) -> None:
        self.broadcaster = broadcaster or EventBroadcaster()
        self.mode = mode
        self.control = ThreadingControl()
        self._journal = journal
        self._artex_base = artex_base_url
        self._engagement = engagement
        self._target = target
        self._model = model
        self._red_backend = red_backend
        self._evidence = evidence
        self._poll_s = poll_s
        self._emitted: list[Event] = []
        self._proj_count = 0
        self._worker: threading.Thread | None = None
        self._done = threading.Event()
        self._error: str | None = None
        self._pump_task: asyncio.Task[None] | None = None
        self._last_state: RunStateValue = "idle"

    # -- state the console/snapshot reads ---------------------------------
    @property
    def running(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    @property
    def started(self) -> bool:
        return self._worker is not None

    @property
    def error(self) -> str | None:
        return self._error

    def run_state_value(self) -> RunStateValue:
        """The acknowledged run state, derived from the real worker/control."""
        if self._error is not None:
            return "done"
        if not self.started:
            return "idle"
        if not self.running:
            return "done"
        if self.control.paused_at is not None:
            return "paused"  # acknowledged: the driver is blocked at a checkpoint
        return "running"

    def _run_state_event(self, state: RunStateValue) -> Event:
        # The mode travels on the model field so the console shows live/recorded/simulated.
        model = f"{self._model or 'review-first'} [{self.mode}]"
        return run_state(
            state, engagement=self._engagement, target=self._target, model=model,
            mode=self.mode, red_backend=self._red_backend,
        )

    def candidate_diff(self, candidate_id: str) -> dict[str, object] | None:
        """Resolve only a diff reference committed to this session's journal."""
        if self._evidence is None or not candidate_id or len(candidate_id) > 100:
            return None
        entries = self._journal.entries
        record = next((e for e in entries if e.action == "blue_candidate"
                       and e.payload.get("candidate_id") == candidate_id), None)
        if record is None:
            return None
        ref = next((r for r in record.refs if r.kind == "diff"
                    and r.record_id == f"blue-diff-{candidate_id}"), None)
        if ref is None:
            return None
        from ares.game.publication import scan_for_secrets  # noqa: PLC0415

        try:
            raw = self._evidence.get(ref)
        except (KeyError, ValueError):
            return None
        if len(raw) > 512_000:
            raise ValueError("diff exceeds the console inspection limit")
        diff = raw.decode("utf-8", errors="replace")
        if scan_for_secrets(diff):
            raise ValueError("diff contains a potential secret")
        transitions = [event for event in project_events(self._journal)
                       if event.get("type") == "candidate" and event.get("id") == candidate_id]
        current = transitions[-1] if transitions else {}
        stage = str(current.get("stage", "generated"))
        source_commit = str(record.payload.get("parent_commit", ""))
        selected_commit = str(current.get("selected_commit", ""))
        lines = diff.splitlines()
        limited = "\n".join(lines[:500])
        if len(limited) > 64_000:
            limited = limited[:64_000]
        return {"id": candidate_id, "finding_id": str(record.payload.get("finding_id", "")),
                "source_commit": source_commit, "selected_commit": selected_commit,
                "stage": stage, "diff": limited,
                "truncated": len(lines) > 500 or len(limited) < len(diff.rstrip("\n")),
                "verification": "not_evaluated"}

    def emitted_events(self) -> list[Event]:
        """The full event history for a (re)connecting client (§15.1)."""
        head = [
            log("info", f"ARES campaign console ({self.mode} mode).", t=0),
            self._run_state_event(self._last_state),
        ]
        return head + list(self._emitted)

    # -- controls that address the real campaign --------------------------
    async def start(self, run_fn: Callable[[], None]) -> None:
        """Start the campaign (or resume a paused one). ``run_fn`` runs the driver."""
        if self.running:
            self.control.resume()
            await self._broadcast_state()
            return
        self._error = None
        self._done.clear()
        self.control.resume()
        self._worker = threading.Thread(target=self._worker_main, args=(run_fn,), daemon=True)
        self._worker.start()
        self._pump_task = asyncio.create_task(self._pump_loop())
        await self._broadcast_state()

    async def pause(self) -> None:
        if not self.running:
            return
        self.control.pause()
        await self.broadcaster.broadcast(
            log("info", "Pause requested — waiting for the current step to reach a checkpoint.")
        )

    async def resume(self) -> None:
        self.control.resume()
        await self._broadcast_state()

    async def stop(self) -> None:
        self.control.stop()
        await self.broadcaster.broadcast(log("warn", "Stop requested — ending after this step."))

    async def aclose(self) -> None:
        """Cancel the pump (e.g. on shutdown); does not stop a running campaign."""
        if self._pump_task is not None:
            self._pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._pump_task

    # -- internals ---------------------------------------------------------
    def _worker_main(self, run_fn: Callable[[], None]) -> None:
        try:
            run_fn()
        except CampaignStopped:
            pass
        except Exception as exc:  # noqa: BLE001 - surface the reason, never crash the server
            self._error = f"{type(exc).__name__}: {exc}"
        finally:
            self._done.set()

    async def _pump_loop(self) -> None:
        try:
            while True:
                await self._pump_once()
                if self._done.is_set() and not self.running:
                    await self._pump_once()  # final drain of the journal tail
                    break
                await asyncio.sleep(self._poll_s)
        finally:
            await self._broadcast_state()
            if self._error is not None:
                await self.broadcaster.broadcast(log("error", f"Campaign ended: {self._error}"))

    async def _pump_once(self) -> None:
        projected = project_events(self._journal, artex_base_url=self._artex_base)
        for event in projected[self._proj_count:]:
            self._emitted.append(event)
            await self.broadcaster.broadcast(event)
        self._proj_count = len(projected)
        await self._broadcast_state()

    async def _broadcast_state(self) -> None:
        state = self.run_state_value()
        if state != self._last_state:
            self._last_state = state
            await self.broadcaster.broadcast(self._run_state_event(state))
