"""The single state writer for one adversarial-repair run (handoff R02).

Section references are to
``docs/research/ares-adversarial-loop-implementation-handoff.md`` (§6.1, §6.2,
§15 restart/recovery).

Everything the controller does durably is written here, and **only** here — one
append-only JSONL file, one writer. The discipline the loop depends on:

* **intent before action.** The controller writes an ``INTENT`` entry describing
  what it is about to do *before* it does it, then performs the action, then
  writes a ``RESULT`` entry that settles that intent. An action whose intent was
  written but whose result was not is exactly what a crash looks like.
* **immutable, referential results.** Entries are append-only and frozen; a
  ``RESULT`` points back at its ``INTENT`` by id and carries immutable evidence
  references (``contracts.EvidenceRef``) rather than inline mutable payloads.
* **restart reconciliation.** On open, the journal is replayed; any intent with
  no settling result is surfaced by :meth:`unsettled_intents` so the controller
  can reconcile the real world before continuing (§15).

This module writes records; it never performs the actions they describe.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import AwareDatetime, Field, JsonValue

from ares.game.contracts import EvidenceRef, Id, Label, RecordedBy, _Record

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class JournalError(RuntimeError):
    """A malformed or out-of-contract journal operation (e.g. double-settle)."""


class EntryKind(StrEnum):
    INTENT = "intent"  # the controller is about to act
    RESULT = "result"  # the outcome of a prior intent
    EVENT = "event"  # a durable observation with no paired action


class JournalEntry(_Record):
    """One immutable line of the run journal.

    ``seq`` is a per-run monotonic counter; ``entry_id`` is derived from it.
    A ``RESULT`` sets ``settles`` to the ``entry_id`` of the intent it closes.
    """

    seq: int = Field(ge=0)
    entry_id: Id
    kind: EntryKind
    at: AwareDatetime
    recorded_by: RecordedBy
    action: Label | None = None  # required on INTENT; the proposed action name
    settles: Id | None = None  # required on RESULT; the intent entry_id
    outcome: Label | None = None  # set on RESULT, e.g. "ok" | "failed" | "aborted"
    detail: Label | None = None
    payload: dict[str, JsonValue] = Field(default_factory=dict)
    refs: tuple[EvidenceRef, ...] = ()


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Journal:
    """Append-only run journal: the loop's one durable state writer."""

    def __init__(
        self,
        path: str | Path,
        run_id: str,
        *,
        recorded_by: RecordedBy = "controller",
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.path = Path(path)
        self.run_id = run_id
        self._default_by: RecordedBy = recorded_by
        self._clock = clock
        self._entries: list[JournalEntry] = []
        self._settled: set[str] = set()
        self._load()

    # -- replay ------------------------------------------------------------
    def _load(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            return
        for lineno, raw in enumerate(self.path.read_text(encoding="utf-8").splitlines(), start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                entry = JournalEntry.model_validate_json(line)
            except ValueError as exc:  # pragma: no cover - corruption guard
                raise JournalError(f"{self.path}:{lineno}: unreadable journal entry") from exc
            self._entries.append(entry)
            if entry.kind is EntryKind.RESULT and entry.settles is not None:
                self._settled.add(entry.settles)

    # -- queries -----------------------------------------------------------
    @property
    def entries(self) -> tuple[JournalEntry, ...]:
        return tuple(self._entries)

    @property
    def next_seq(self) -> int:
        return len(self._entries)

    def unsettled_intents(self) -> tuple[JournalEntry, ...]:
        """Intents written with no settling result — the restart reconciliation set."""
        return tuple(
            e
            for e in self._entries
            if e.kind is EntryKind.INTENT and e.entry_id not in self._settled
        )

    # -- writing -----------------------------------------------------------
    def _append(self, entry: JournalEntry) -> JournalEntry:
        line = entry.model_dump_json(exclude_none=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._entries.append(entry)
        return entry

    def _new_id(self, seq: int) -> str:
        return f"{self.run_id}-{seq:06d}"

    def record_intent(
        self,
        action: str,
        *,
        payload: Mapping[str, JsonValue] | None = None,
        detail: str | None = None,
        recorded_by: RecordedBy | None = None,
    ) -> JournalEntry:
        """Write what the controller is about to do, before it does it."""
        seq = self.next_seq
        return self._append(
            JournalEntry(
                seq=seq,
                entry_id=self._new_id(seq),
                kind=EntryKind.INTENT,
                at=self._clock(),
                recorded_by=recorded_by or self._default_by,
                action=action,
                detail=detail,
                payload=dict(payload or {}),
            )
        )

    def record_result(
        self,
        intent_id: str,
        outcome: str,
        *,
        payload: Mapping[str, JsonValue] | None = None,
        detail: str | None = None,
        refs: tuple[EvidenceRef, ...] = (),
        recorded_by: RecordedBy | None = None,
    ) -> JournalEntry:
        """Settle a prior intent with its outcome and immutable evidence refs."""
        intent = next((e for e in self._entries if e.entry_id == intent_id), None)
        if intent is None or intent.kind is not EntryKind.INTENT:
            raise JournalError(f"no intent {intent_id!r} to settle")
        if intent_id in self._settled:
            raise JournalError(f"intent {intent_id!r} is already settled")
        seq = self.next_seq
        entry = self._append(
            JournalEntry(
                seq=seq,
                entry_id=self._new_id(seq),
                kind=EntryKind.RESULT,
                at=self._clock(),
                recorded_by=recorded_by or self._default_by,
                settles=intent_id,
                outcome=outcome,
                detail=detail,
                payload=dict(payload or {}),
                refs=refs,
            )
        )
        self._settled.add(intent_id)
        return entry

    def record_event(
        self,
        action: str,
        *,
        payload: Mapping[str, JsonValue] | None = None,
        detail: str | None = None,
        refs: tuple[EvidenceRef, ...] = (),
        recorded_by: RecordedBy | None = None,
    ) -> JournalEntry:
        """Write a durable observation that pairs with no action."""
        seq = self.next_seq
        return self._append(
            JournalEntry(
                seq=seq,
                entry_id=self._new_id(seq),
                kind=EntryKind.EVENT,
                at=self._clock(),
                recorded_by=recorded_by or self._default_by,
                action=action,
                detail=detail,
                payload=dict(payload or {}),
                refs=refs,
            )
        )
