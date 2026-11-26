"""Tests for the per-kind exploration-node state machines."""

import pytest

from ares.red.graph.states import IllegalTransition, legal_states, transition
from ares.red.graph.types import NodeKind, Verdict


def test_intent_legal_transition() -> None:
    assert transition(NodeKind.INTENT, "open", "running") == "running"


def test_intent_illegal_transition() -> None:
    with pytest.raises(IllegalTransition):
        transition(NodeKind.INTENT, "open", "done")


def test_terminal_intent_cannot_return_to_running() -> None:
    with pytest.raises(IllegalTransition):
        transition(NodeKind.INTENT, "done", "running")


def test_intent_distinguishes_why_it_stopped() -> None:
    # done, exhausted and stopped are all reachable terminal states from running.
    assert transition(NodeKind.INTENT, "running", "done") == "done"
    assert transition(NodeKind.INTENT, "running", "exhausted") == "exhausted"
    assert transition(NodeKind.INTENT, "running", "stopped") == "stopped"


def test_goal_legal_and_illegal() -> None:
    assert transition(NodeKind.GOAL, "open", "met") == "met"
    with pytest.raises(IllegalTransition):
        transition(NodeKind.GOAL, "met", "open")


def test_fact_legal_and_illegal() -> None:
    # Fact lifecycle state is independent of confidence (observed/inferred).
    assert transition(NodeKind.FACT, "active", "dismissed") == "dismissed"
    with pytest.raises(IllegalTransition):
        transition(NodeKind.FACT, "dismissed", "active")
    # 'origin' is the protected seed fact: terminal, never dismissed/deleted.
    with pytest.raises(IllegalTransition):
        transition(NodeKind.FACT, "origin", "dismissed")


def test_finding_legal_and_illegal() -> None:
    assert (
        transition(NodeKind.FINDING, Verdict.NEEDS_VALIDATION, Verdict.CONFIRMED)
        == Verdict.CONFIRMED
    )
    with pytest.raises(IllegalTransition):
        transition(NodeKind.FINDING, Verdict.CONFIRMED, Verdict.NEEDS_VALIDATION)


def test_hint_legal_and_illegal() -> None:
    assert transition(NodeKind.HINT, "active", "consumed") == "consumed"
    with pytest.raises(IllegalTransition):
        transition(NodeKind.HINT, "consumed", "active")


def test_unknown_state_is_rejected() -> None:
    with pytest.raises(IllegalTransition):
        transition(NodeKind.INTENT, "open", "nonsense")


def test_begin_has_no_state_machine() -> None:
    with pytest.raises(IllegalTransition):
        legal_states(NodeKind.BEGIN)


def test_intent_can_be_soft_deleted() -> None:
    assert transition(NodeKind.INTENT, "open", "deleted") == "deleted"
    assert transition(NodeKind.INTENT, "running", "deleted") == "deleted"
    with pytest.raises(IllegalTransition):
        transition(NodeKind.INTENT, "deleted", "running")  # deleted is terminal
