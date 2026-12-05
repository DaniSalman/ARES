"""R02 journal: intent-before-action, immutable results, restart reconciliation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ares.game.contracts import EvidenceRef
from ares.game.journal import EntryKind, Journal, JournalError


def _journal(tmp_path: Path) -> Journal:
    clock = iter(datetime(2026, 12, 4, 12, 0, s, tzinfo=UTC) for s in range(60))
    return Journal(tmp_path / "game.jsonl", "run1", clock=lambda: next(clock))


def test_intent_then_result_settles_and_ids_are_monotonic(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    intent = j.record_intent("request_blue_repair", payload={"finding": "F1"})
    assert intent.entry_id == "run1-000000"
    assert j.unsettled_intents() == (intent,)

    ref = EvidenceRef(record_id="ev-1", kind="diff")
    result = j.record_result(intent.entry_id, "ok", refs=(ref,))
    assert result.entry_id == "run1-000001"
    assert result.settles == intent.entry_id
    assert result.refs == (ref,)
    assert j.unsettled_intents() == ()


def test_unsettled_intent_is_surfaced(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    j.record_intent("deploy_candidate")
    done = j.record_intent("request_blue_repair")
    j.record_result(done.entry_id, "ok")
    assert [e.action for e in j.unsettled_intents()] == ["deploy_candidate"]


def test_double_settle_and_unknown_intent_raise(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    intent = j.record_intent("x")
    j.record_result(intent.entry_id, "ok")
    with pytest.raises(JournalError):
        j.record_result(intent.entry_id, "ok")  # already settled
    with pytest.raises(JournalError):
        j.record_result("run1-999999", "ok")  # unknown


def test_restart_reconciliation_replays_the_file(tmp_path: Path) -> None:
    path = tmp_path / "game.jsonl"
    first = Journal(path, "run1")
    first.record_intent("deploy_candidate")  # left unsettled (a "crash")
    settled = first.record_intent("steer_red")
    first.record_result(settled.entry_id, "ok")

    # A fresh process opens the same file.
    reopened = Journal(path, "run1")
    assert len(reopened.entries) == 3
    assert [e.action for e in reopened.unsettled_intents()] == ["deploy_candidate"]
    # And it continues the sequence where the file left off.
    nxt = reopened.record_event("note")
    assert nxt.entry_id == "run1-000003"


def test_event_pairs_with_no_action(tmp_path: Path) -> None:
    j = _journal(tmp_path)
    ev = j.record_event("artex_finding_imported", payload={"id": "A1"})
    assert ev.kind is EntryKind.EVENT
    assert j.unsettled_intents() == ()
