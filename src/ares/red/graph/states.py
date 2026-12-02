"""Per-kind state machines for exploration nodes.

Each :class:`~ares.red.graph.types.NodeKind` that carries a lifecycle has an
explicit set of legal states and legal transitions. :func:`transition` is the
sole validator: it returns the new state on a legal move and raises
:class:`IllegalTransition` otherwise, so a node is never mutated through an
illegal edge of its state graph.

Terminal states are modelled as states with no outgoing transitions. In
particular an intent distinguishes *why* it stopped (``done`` vs ``exhausted``
vs ``stopped`` …) and, once terminal, cannot return to ``running``. Finding
states are the project verdict taxonomy, reused verbatim from
:class:`ares.findings.Verdict` so there is one source of truth.
"""

from __future__ import annotations

from ares.red.graph.types import NodeKind, Verdict

__all__ = ["IllegalTransition", "legal_states", "transition"]


class IllegalTransition(ValueError):
    """Raised when a node is moved to a state that is not a legal transition."""


# kind -> {state: frozenset(legal target states)}. A state mapped to an empty
# set is terminal (no outgoing transition). A state absent from a kind's map is
# not a legal state for that kind at all.
_TRANSITIONS: dict[NodeKind, dict[str, frozenset[str]]] = {
    # open -> running -> {done, blocked, exhausted, stopped, paused}; paused -> open.
    # `deleted` is a soft-delete reachable from any non-terminal state (ARTEX parity).
    NodeKind.INTENT: {
        "open": frozenset({"running", "deleted"}),
        "running": frozenset({"done", "blocked", "exhausted", "stopped", "paused", "deleted"}),
        "paused": frozenset({"open", "deleted"}),
        "done": frozenset(),
        "blocked": frozenset(),
        "exhausted": frozenset(),
        "stopped": frozenset(),
        "deleted": frozenset(),
    },
    # open -> {met, abandoned}.
    NodeKind.GOAL: {
        "open": frozenset({"met", "abandoned"}),
        "met": frozenset(),
        "abandoned": frozenset(),
    },
    # A fact's lifecycle state is INDEPENDENT of its confidence (observed/inferred,
    # stored in its own column): 'active' (recorded), 'dismissed' (retracted), and
    # 'origin' (the protected seed/root fact every intent traces back to). ARTEX
    # parity: ARTEX keeps fact state in {confirmed, dismissed, origin} with confidence
    # in the payload — we rename its 'confirmed' fact-state to 'active' so it never
    # collides with the finding verdict taxonomy. 'origin' is terminal (never deleted).
    NodeKind.FACT: {
        "active": frozenset({"dismissed"}),
        "dismissed": frozenset(),
        "origin": frozenset(),
    },
    # Finding states ARE the verdict taxonomy. needs_validation is the only
    # non-terminal state; confirmed/rejected are terminal. (The graph only
    # reaches 'confirmed' via the confirmer — that binding lives in the store,
    # not in this pure legality check.)
    NodeKind.FINDING: {
        Verdict.NEEDS_VALIDATION: frozenset({Verdict.CONFIRMED, Verdict.REJECTED}),
        Verdict.CONFIRMED: frozenset(),
        Verdict.REJECTED: frozenset(),
    },
    # active -> consumed.
    NodeKind.HINT: {
        "active": frozenset({"consumed"}),
        "consumed": frozenset(),
    },
    # v2 summary: active -> superseded (the node is kept; its covers edges are dropped).
    NodeKind.SUMMARY: {
        "active": frozenset({"superseded"}),
        "superseded": frozenset(),
    },
}


def legal_states(kind: NodeKind) -> frozenset[str]:
    """Return the set of legal states for ``kind``.

    Raises :class:`IllegalTransition` if the kind has no state machine (e.g.
    ``begin``, the run root, which carries no lifecycle).
    """
    states = _TRANSITIONS.get(kind)
    if states is None:
        raise IllegalTransition(f"node kind {kind!r} has no state machine")
    return frozenset(states)


def transition(kind: NodeKind, current: str, target: str) -> str:
    """Validate a state change and return the new state.

    Returns ``target`` when moving from ``current`` to ``target`` is legal for
    ``kind``; raises :class:`IllegalTransition` when the kind has no state
    machine, when either state is unknown for the kind, or when the move is not
    a declared transition (including any move out of a terminal state).
    """
    states = _TRANSITIONS.get(kind)
    if states is None:
        raise IllegalTransition(f"node kind {kind!r} has no state machine")
    if current not in states:
        raise IllegalTransition(f"{current!r} is not a legal state for {kind!r}")
    if target not in states:
        raise IllegalTransition(f"{target!r} is not a legal state for {kind!r}")
    if target not in states[current]:
        raise IllegalTransition(
            f"illegal {kind} transition {current!r} -> {target!r}"
        )
    return target
