"""R03 ARTEX adapter: scoped, journaled imports that preserve native claims only."""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from ares.game.artex_adapter import (
    ArtexAdapter,
    ArtexError,
    ArtexVariant,
    FindingSummary,
    PostAck,
    TaskSpec,
)
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal
from ares.scope import ScopeError, ScopeGuard
from ares.scope.allowlist import Allowlist

if TYPE_CHECKING:
    from collections.abc import Mapping

_BASE = "http://localhost:18787"
_TARGET = "http://localhost:3000"


class FakeTransport:
    """A canned ARTEX API for offline adapter tests."""

    def __init__(self) -> None:
        self.config: dict[str, object] = {
            "worker_prompt_variant": "tier1_page_source",
            "worker_prompt_version": 9,
            "traffic_capture": True,
            "agent_traffic_binding": True,
            "llm_mode": True,
            "scope_targets": ["localhost"],
        }
        self.task: dict[str, object] = {"status": "running", "in_flight": True}
        self.findings_pages: dict[int, list[dict[str, object]]] = {}
        self.finding: dict[str, object] = {}
        self.activity: dict[str, object] = {"entries": [], "next_cursor": 0}
        self.report = b"# ARTEX report\nfindings...\n"
        self.traffic: dict[str, object] = {"exchanges": []}
        self.chat = PostAck(status=202, body={"conversation_id": "C1"})
        self.retest = PostAck(status=202, body={"retest_id": "RT1"})
        self.retests: dict[str, object] = {"retests": []}
        self.created: list[Mapping[str, object]] = []
        self.stopped: list[str] = []

    def get_config(self) -> Mapping[str, object]:
        return self.config

    def create_task(self, payload: Mapping[str, object]) -> Mapping[str, object]:
        self.created.append(payload)
        return {"task_id": "T1"}

    def get_task(self, task_id: str) -> Mapping[str, object]:
        return self.task

    def control_task(self, task_id: str, action: str) -> Mapping[str, object]:
        self.task = {"status": "paused", "in_flight": False, "end_reason": "operator_paused"}
        return {}

    def get_activity(self, task_id: str, since: int) -> Mapping[str, object]:
        return self.activity

    def list_findings(self, task_id: str, page: int, limit: int) -> Mapping[str, object]:
        return {"findings": self.findings_pages.get(page, [])}

    def get_finding(self, finding_id: str) -> Mapping[str, object]:
        return self.finding

    def get_report(self, task_id: str) -> bytes:
        return self.report

    def get_finding_traffic(self, finding_id: str) -> Mapping[str, object]:
        return self.traffic

    def post_chat(self, task_id: str, message: str) -> PostAck:
        return self.chat

    def get_chat_status(self, task_id: str) -> Mapping[str, object]:
        return {}

    def create_retest(self, finding_id: str, notes: str) -> PostAck:
        return self.retest

    def list_retests(self, finding_id: str) -> Mapping[str, object]:
        return self.retests

    def stop_conversation(self, conversation_id: str) -> Mapping[str, object]:
        self.stopped.append(conversation_id)
        return {}


def _guard() -> ScopeGuard:
    allow = Allowlist(
        hostnames=frozenset({"localhost", "127.0.0.1"}),
        networks=(ipaddress.ip_network("127.0.0.0/8"),),
    )
    return ScopeGuard(allow)


def _adapter(tmp_path: Path, transport: FakeTransport | None = None) -> ArtexAdapter:
    clock = iter(datetime(2026, 12, 4, 12, 0, s % 60, tzinfo=UTC) for s in range(600))
    return ArtexAdapter(
        transport or FakeTransport(),
        _guard(),
        Journal(tmp_path / "game.jsonl", "run1"),
        EvidenceStore(tmp_path / "ev"),
        base_url=_BASE,
        artex_revision="e38f58d4",
        clock=lambda: next(clock),
    )


def _spec() -> TaskSpec:
    return TaskSpec(target=_TARGET, goal="assess the app", structural_scope=("localhost",))


# -- construction / scope ---------------------------------------------------
def test_out_of_scope_base_url_is_refused_at_construction(tmp_path: Path) -> None:
    with pytest.raises(ScopeError):
        ArtexAdapter(
            FakeTransport(),
            _guard(),
            Journal(tmp_path / "j.jsonl", "r"),
            EvidenceStore(tmp_path / "ev"),
            base_url="http://evil.example.com",
            artex_revision="e38f58d4",
        )


def test_create_task_refuses_out_of_scope_target(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path)
    bad = TaskSpec(target="http://evil.example.com", goal="x", structural_scope=("localhost",))
    with pytest.raises(ArtexError):
        adapter.create_task(bad)


# -- runtime config ---------------------------------------------------------
def test_observe_runtime_config_capture_ready_and_variant(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path)
    config = adapter.observe_runtime_config()
    assert config.worker_prompt_variant is ArtexVariant.TIER1_PAGE_SOURCE
    assert config.worker_prompt_version == 9
    assert config.capture_ready is True
    assert config.note is None


def test_observe_runtime_config_flags_missing_binding(tmp_path: Path) -> None:
    t = FakeTransport()
    t.config = {"worker_prompt_variant": "stock", "traffic_capture": False}
    config = _adapter(tmp_path, t).observe_runtime_config()
    assert config.worker_prompt_variant is ArtexVariant.STOCK
    assert config.capture_ready is False
    assert config.note is not None and "no bound native proof" in config.note


def test_unknown_variant_is_recorded_not_guessed(tmp_path: Path) -> None:
    t = FakeTransport()
    t.config = {"worker_prompt_variant": "something_else"}
    assert _adapter(tmp_path, t).observe_runtime_config().worker_prompt_variant is (
        ArtexVariant.UNKNOWN
    )


# -- lifecycle --------------------------------------------------------------
def test_create_task_binds_revision_and_deployment_and_journals(tmp_path: Path) -> None:
    j = Journal(tmp_path / "game.jsonl", "run1")
    adapter = ArtexAdapter(
        FakeTransport(), _guard(), j, EvidenceStore(tmp_path / "ev"),
        base_url=_BASE, artex_revision="e38f58d4",
    )
    ref = adapter.create_task(_spec(), deployment_id="dep-1")
    assert ref.task_id == "T1"
    assert ref.artex_revision == "e38f58d4"
    assert ref.deployment_id == "dep-1"
    assert ref.target_host == "localhost"
    assert j.unsettled_intents() == ()  # the create intent is settled


def test_poll_task_does_not_treat_quiet_as_complete(tmp_path: Path) -> None:
    t = FakeTransport()
    t.task = {"status": "running", "in_flight": False}  # quiet, but no end_reason
    adapter = _adapter(tmp_path, t)
    ref = adapter.create_task(_spec())
    assert adapter.poll_task(ref).complete is False
    t.task = {"status": "done", "in_flight": False, "end_reason": "completed"}
    assert adapter.poll_task(ref).complete is True


# -- imports ----------------------------------------------------------------
def test_import_activity_drops_replays_and_advances_cursor(tmp_path: Path) -> None:
    t = FakeTransport()
    t.activity = {
        "entries": [
            {"seq": 3, "kind": "intent", "text": "a"},
            {"seq": 3, "kind": "intent", "text": "dup"},
            {"seq": 2, "kind": "fact"},  # already imported (<= since)
            {"seq": 5, "kind": "worker"},
        ],
        "next_cursor": 5,
    }
    page = _adapter(tmp_path, t).import_activity(_mkref(tmp_path, t), since=2)
    assert [e.seq for e in page.entries] == [3, 5]
    assert page.next_cursor == 5
    # Entries are persisted to the immutable store BEFORE the cursor advances.
    assert page.persisted is not None
    assert EvidenceStore(tmp_path / "ev").get(page.persisted)  # the blob is retrievable


def test_empty_activity_persists_nothing_and_holds_the_cursor(tmp_path: Path) -> None:
    t = FakeTransport()
    t.activity = {"entries": [], "next_cursor": 0}
    page = _adapter(tmp_path, t).import_activity(_mkref(tmp_path, t), since=7)
    assert page.entries == ()
    assert page.persisted is None
    assert page.next_cursor == 7  # unchanged


def test_stop_retest_conversation_is_journaled(tmp_path: Path) -> None:
    t = FakeTransport()
    j = Journal(tmp_path / "game.jsonl", "run1")
    adapter = ArtexAdapter(
        t, _guard(), j, EvidenceStore(tmp_path / "ev"),
        base_url=_BASE, artex_revision="e38f58d4",
    )
    adapter.stop_retest_conversation("C1")
    assert t.stopped == ["C1"]
    assert j.unsettled_intents() == ()  # intent was settled


def test_import_findings_paginates(tmp_path: Path) -> None:
    t = FakeTransport()
    t.findings_pages = {
        1: [{"finding_id": "F1", "title": "a"}, {"finding_id": "F2", "title": "b"}],
        2: [{"finding_id": "F3", "title": "c"}],
    }
    found = _adapter(tmp_path, t).import_findings(_mkref(tmp_path, t), limit=2)
    assert [f.finding_id for f in found] == ["F1", "F2", "F3"]


def test_finding_detail_preserves_native_claim_and_marks_staleness(tmp_path: Path) -> None:
    t = FakeTransport()
    t.finding = {
        "status": "verified",
        "poe_level": "3",
        "confidence_rationale": "bound proof attached",
        "report_stale": True,
        # no evidence_version / report_evidence_version -> missing binding
    }
    summary = FindingSummary(finding_id="F1", title="idor")
    detail = _adapter(tmp_path, t).import_finding_detail(summary)
    assert detail.report_stale is True
    assert detail.missing_binding is True
    claim = detail.native_claim()
    assert claim.source == "artex"
    assert claim.label == "verified"  # preserved verbatim, never an ARES truth
    assert claim.poe_level == "3"


def test_export_report_is_immutable_and_hashed(tmp_path: Path) -> None:
    t = FakeTransport()
    adapter = _adapter(tmp_path, t)
    ref = adapter.create_task(_spec())
    export = adapter.export_report(ref)
    assert export.evidence_ref.sha256 is not None
    store = EvidenceStore(tmp_path / "ev")
    assert store.get(export.evidence_ref) == t.report


# -- steering / retests -----------------------------------------------------
def test_steer_202_is_accepted_not_completed(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path)
    ref = adapter.create_task(_spec())
    ack = adapter.steer(ref, "recheck ownership under valid roles")
    assert ack.accepted is True
    assert ack.completed is False
    assert ack.note is not None


def test_steer_refuses_a_closed_phase(tmp_path: Path) -> None:
    adapter = _adapter(tmp_path)
    ref = adapter.create_task(_spec())
    with pytest.raises(ArtexError):
        adapter.steer(ref, "late steer", phase_closed=True)


def test_reused_retest_is_held_for_binding(tmp_path: Path) -> None:
    t = FakeTransport()
    t.retest = PostAck(status=200, body={"retest_id": "RT9"})  # 200 => reused
    obs = _adapter(tmp_path, t).request_retest("F1", "recheck the original trigger")
    assert obs.reused is True
    assert obs.held_for_binding is True


def test_fresh_retest_is_not_reused(tmp_path: Path) -> None:
    obs = _adapter(tmp_path).request_retest("F1", "recheck")
    assert obs.reused is False
    assert obs.held_for_binding is False


def test_retest_notes_over_cap_refused(tmp_path: Path) -> None:
    with pytest.raises(ArtexError):
        _adapter(tmp_path).request_retest("F1", "x" * 4001)


def _mkref(tmp_path: Path, t: FakeTransport) -> object:
    # A task ref built through the real create path, so scope + journal apply.
    return _adapter(tmp_path, t).create_task(_spec())
