"""The ARES app event contract — server side.

These builders produce the exact JSON dicts the operator console
(``ui/index.html``) already consumes. There are ten backend event types; two of them
mirror the real Python schema so the backend and the view never drift:

* ``step``    mirrors :class:`ares.red.engine.Step` (``index``/``thought``/
  ``action``/``observation``) plus an ``agent`` tag.
* ``finding`` mirrors :class:`ares.findings.Finding` (and its nested
  ``ProofOfConcept`` / ``Verdict`` / ``VulnClass``). A real ``Finding`` can be
  serialized straight to a ``finding`` event with :func:`finding_from_model`.

The remaining eight (``run_state``, ``agent_status``, ``handoff``,
``scope_decision``, ``loop_state``, ``usage``, ``log``, ``candidate``) are UI-defined; their
shapes are documented in ``ui/README.md``.

Every backend event is a plain ``dict`` with a ``type`` key (and usually a ``t`` =
ms-since-run-start key). ``EventBroadcaster`` fans serialized events out to all
connected WebSocket clients, one :class:`asyncio.Queue` per client.

This module runs nothing offensive and talks to no target.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from ares.findings import Finding
    from ares.red.engine import Step

# The ten backend event types, in the same order the frontend lists them.
EVENT_TYPES: tuple[str, ...] = (
    "run_state",
    "agent_status",
    "handoff",
    "step",
    "scope_decision",
    "finding",
    "loop_state",
    "usage",
    "log",
    "candidate",
)

RunStateValue = Literal["idle", "running", "verifying", "patching", "paused", "done"]
AgentName = Literal["orchestrator", "red", "blue"]
AgentStatusValue = Literal["idle", "thinking", "tool", "waiting", "done"]
DecisionValue = Literal["allow", "deny"]
PhaseValue = Literal["exploit", "patch", "retest", "closed"]
LogLevel = Literal["info", "warn", "error"]

Event = dict[str, Any]


def _clean(event: Event) -> Event:
    """Drop ``None``-valued optional keys so the wire shape stays tidy.

    ``type`` and ``t`` are always kept (``t`` may legitimately be ``0``); the
    frontend stamps ``t`` itself if it is absent.
    """
    return {k: v for k, v in event.items() if v is not None or k in ("type", "t")}


# --------------------------------------------------------------------------- #
# Builders — one per event type. All mirror the frontend contract exactly.
# --------------------------------------------------------------------------- #
def run_state(
    state: RunStateValue,
    *,
    engagement: str | None = None,
    target: str | None = None,
    model: str | None = None,
    mode: str | None = None,
    red_backend: str | None = None,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "run_state", "t": t, "state": state,
        "engagement": engagement, "target": target, "model": model,
        "mode": mode, "red_backend": red_backend,
    })


def agent_status(
    agent: AgentName,
    status: AgentStatusValue,
    *,
    activity: str | None = None,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "agent_status", "t": t,
        "agent": agent, "status": status, "activity": activity,
    })


def handoff(
    frm: str,
    to: str,
    reason: str,
    *,
    directive: str | None = None,
    t: int | None = None,
) -> Event:
    """A handoff between agents.

    ``reason`` is a short label the console renders on the divider. ``directive``
    carries the Orchestrator's full instruction (architecture brief, guided
    confirm-plan, clean report, reject-and-deepen, re-test request, close
    verdict) or an agent's report back (Red's discovery/variation report, Blue's
    methodology brief). Directives are DESCRIPTIVE prose only — no payloads or
    commands. The wire key is "from" (a Python keyword), so build the dict here.
    """
    return _clean({
        "type": "handoff", "t": t,
        "from": frm, "to": to, "reason": reason, "directive": directive,
    })


def step(
    agent: str,
    index: int,
    thought: str,
    action: str,
    observation: str,
    *,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "step", "t": t, "agent": agent,
        "index": index, "thought": thought, "action": action, "observation": observation,
    })


def step_from_model(agent: str, s: Step, *, t: int | None = None) -> Event:
    """Serialize a real :class:`ares.red.engine.Step` to a ``step`` event."""
    return step(agent, s.index, s.thought, s.action, s.observation, t=t)


def scope_decision(
    agent: str,
    target: str,
    decision: DecisionValue,
    rule: str,
    *,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "scope_decision", "t": t,
        "agent": agent, "target": target, "decision": decision, "rule": rule,
    })


def finding_from_model(f: Finding, *, t: int | None = None) -> Event:
    """Serialize a real :class:`ares.findings.Finding` to a ``finding`` event.

    Uses ``model_dump(mode="json")`` so enums/datetimes become JSON scalars and
    the field names mirror the schema exactly; a ``type`` key is added on top.
    """
    data = f.model_dump(mode="json")
    data["type"] = "finding"
    if t is not None:
        data["t"] = t
    return data


def loop_state(
    finding_id: str,
    phase: PhaseValue,
    *,
    note: str | None = None,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "loop_state", "t": t,
        "finding_id": finding_id, "phase": phase, "note": note,
    })


def usage(
    tokens_in: int,
    tokens_out: int,
    cost_usd: float,
    elapsed_s: int,
    steps: int,
    *,
    t: int | None = None,
) -> Event:
    return _clean({
        "type": "usage", "t": t,
        "tokens_in": tokens_in, "tokens_out": tokens_out,
        "cost_usd": cost_usd, "elapsed_s": elapsed_s, "steps": steps,
    })


def log(
    level: LogLevel,
    text: str,
    *,
    agent: str | None = None,
    t: int | None = None,
) -> Event:
    return _clean({"type": "log", "t": t, "level": level, "text": text, "agent": agent})


def candidate(
    candidate_id: str,
    finding_id: str,
    stage: str,
    *,
    source_commit: str | None = None,
    selected_commit: str | None = None,
    t: int | None = None,
) -> Event:
    """A journal-backed Blue candidate transition; never a verification claim."""
    return _clean({
        "type": "candidate", "t": t, "id": candidate_id,
        "finding_id": finding_id, "stage": stage, "source_commit": source_commit,
        "selected_commit": selected_commit,
    })


# --------------------------------------------------------------------------- #
# EventBroadcaster — fan events out to every connected WebSocket client.
# --------------------------------------------------------------------------- #
class EventBroadcaster:
    """Async pub/sub: one bounded :class:`asyncio.Queue` per connected client.

    A client :meth:`subscribe`\\s to obtain its queue, drains it in its own task,
    and :meth:`unsubscribe`\\s on disconnect. :meth:`broadcast` never blocks the
    producer: if a slow client's queue is full the event is dropped for that
    client only (the console is a live view, not an audit log).
    """

    def __init__(self, maxsize: int = 1000) -> None:
        self._maxsize = maxsize
        self._queues: set[asyncio.Queue[Event]] = set()

    def subscribe(self) -> asyncio.Queue[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._maxsize)
        self._queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[Event]) -> None:
        self._queues.discard(q)

    async def broadcast(self, event: Event) -> None:
        for q in list(self._queues):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # drop for this slow client only

    @property
    def client_count(self) -> int:
        return len(self._queues)
