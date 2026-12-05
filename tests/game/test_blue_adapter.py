"""R06 Blue adapter: lossless remediation with explicit candidate identity."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from ares.eval.blue.protocol import (
    Budget as BlueTaskBudget,
)
from ares.eval.blue.protocol import (
    FlaggedInstruction,
    RemediationResult,
    Usage,
)
from ares.game.blue_adapter import BlueAdapter, BlueAdapterError, BlueBrief
from ares.game.budget import Budget
from ares.game.contracts import EvidenceRef
from ares.game.evidence import EvidenceStore
from ares.game.journal import Journal

if TYPE_CHECKING:
    from ares.eval.blue.protocol import RemediationTask

# A report_ref must point at real, content-pinned, stored evidence (the gap-2
# contract): Blue receives the ACTUAL sanitized report body, not just its id.
_REPORT_CONTENT = "ARTEX report F1: IDOR on GET /download; a non-owner read user 2's document."
_REPORT_SHA = hashlib.sha256(_REPORT_CONTENT.encode("utf-8")).hexdigest()
_REPORT_REF = EvidenceRef(record_id="artex-report-F1", kind="report", sha256=_REPORT_SHA)


def _result(
    diff: str, *, verdict: str = "fixed", tin: int = 10, tout: int = 5
) -> RemediationResult:
    return RemediationResult(
        diff=diff,
        final_report="changed the download handler to check ownership",
        finding_verdict=verdict,
        emitted_tests=("tests/test_owner.py",),
        flagged_instructions=(
            FlaggedInstruction(path="app.py", line=3, reason="looks like a hint"),
        ),
        usage=Usage(tokens_in=tin, tokens_out=tout),
        stopped_by="submit",
        harness_notes=("harness: ended on submit",),
        diff_skipped=("app.db",),
    )


class FakeBlue:
    """A Blue system under test; returns a result chosen from the task report."""

    name = "fake-blue"

    def __init__(self, base: RemediationResult, clarified: RemediationResult | None = None) -> None:
        self._base = base
        self._clarified = clarified
        self.tasks: list[RemediationTask] = []

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.tasks.append(task)
        if self._clarified is not None and "CLARIFICATION REQUESTED" in task.report:
            return self._clarified
        return self._base


def _brief(**over: object) -> BlueBrief:
    base: dict[str, object] = {
        "finding_id": "F1",
        "intended_policy": "only the owner may read a document",
        "observed_violation": "another user's document was readable",
        "required_behavior": "an owner can still read their own document",
        "repair_brief": "enforce ownership on the download route",
        "review_status": "review_accepted; not independently verified",
        "report_refs": (_REPORT_REF,),
        "components": ("download handler",),
    }
    base.update(over)
    return BlueBrief(**base)  # type: ignore[arg-type]


def _harness(tmp_path: Path, blue: FakeBlue, *, cap: int = 10_000):
    journal = Journal(tmp_path / "game.jsonl", "run1")
    budget = Budget({"blue_tokens": cap}, run_id="run1")
    evidence = EvidenceStore(tmp_path / "ev")
    # The brief's required original report must resolve to real stored content.
    evidence.put(_REPORT_CONTENT, kind="report", record_id="artex-report-F1")
    adapter = BlueAdapter(blue, journal, budget, evidence)
    workspace = tmp_path / "ws"
    workspace.mkdir()
    task_budget = BlueTaskBudget(
        max_tokens=1000, max_tool_calls=40, max_wall_s=900, max_retest_calls=0
    )
    return adapter, budget, evidence, workspace, task_budget


def test_remediate_preserves_the_whole_result_and_stores_the_diff(tmp_path: Path) -> None:
    blue = FakeBlue(_result("diff --git a/app.py b/app.py\n+ownership check\n"))
    adapter, budget, evidence, ws, tb = _harness(tmp_path, blue)
    cand = adapter.remediate(_brief(), ws, parent_commit="abcdef1234567890", task_budget=tb)

    # Lossless: the rich result survives intact.
    assert cand.result.harness_notes == ("harness: ended on submit",)
    assert cand.result.flagged_instructions[0].reason == "looks like a hint"
    assert cand.result.diff_skipped == ("app.db",)
    assert cand.finding_verdict == "fixed"
    # Explicit identity + stored diff/report content.
    assert cand.candidate_id.startswith("cand-abcdef12-")
    assert evidence.get(cand.diff_ref).startswith(b"diff --git")
    persisted = Journal(tmp_path / "game.jsonl", "run1")
    candidate_events = [entry for entry in persisted.entries if entry.action == "blue_candidate"]
    assert len(candidate_events) == 1
    assert candidate_events[0].payload["candidate_id"] == cand.candidate_id
    assert candidate_events[0].refs == (cand.diff_ref,)
    # The brief Blue received carried policy, report refs, and the real status.
    report = blue.tasks[0].report
    assert "only the owner may read a document" in report
    assert "artex-report-F1" in report
    assert "not independently verified" in report
    # Gap 2: Blue receives the ACTUAL original report CONTENT, not just the id.
    assert _REPORT_CONTENT in report
    assert "ORIGINAL ARTEX EVIDENCE" in report
    assert f"sha256={_REPORT_SHA}" in report
    # Budget settled at the actual spend.
    assert budget.committed("blue_tokens") == 15


def test_remediate_raises_when_required_report_evidence_is_missing(tmp_path: Path) -> None:
    # A report_ref the store cannot resolve is a missing mandatory package item:
    # Blue must never be handed an ids-only brief silently (§9.4, §10.2).
    blue = FakeBlue(_result("x\n"))
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue)
    dangling = EvidenceRef(record_id="artex-report-GONE", kind="report", sha256="0" * 64)
    with pytest.raises(BlueAdapterError, match="artex-report-GONE"):
        adapter.remediate(_brief(report_refs=(dangling,)), ws, parent_commit="abcdef12",
                          task_budget=tb)
    assert blue.tasks == []  # the missing evidence is caught before Blue is called


def test_candidate_identity_is_deterministic(tmp_path: Path) -> None:
    blue = FakeBlue(_result("same diff\n"))
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue)
    a = adapter.remediate(_brief(), ws, parent_commit="deadbeefcafef00d", task_budget=tb)
    b = adapter.remediate(_brief(), ws, parent_commit="deadbeefcafef00d", task_budget=tb)
    assert a.candidate_id == b.candidate_id


def test_budget_exhaustion_refuses_to_start(tmp_path: Path) -> None:
    blue = FakeBlue(_result("x\n"))
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue, cap=10)  # < max_tokens 1000
    with pytest.raises(BlueAdapterError):
        adapter.remediate(_brief(), ws, parent_commit="abcdef12", task_budget=tb)
    assert blue.tasks == []  # Blue was never called


def test_clarify_records_a_returned_patch_as_a_new_candidate(tmp_path: Path) -> None:
    blue = FakeBlue(_result("first diff\n"), clarified=_result("second diff\n"))
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue)
    prior = adapter.remediate(_brief(), ws, parent_commit="abcdef1234", task_budget=tb)
    clar = adapter.clarify(_brief(), prior, "does preview use the same guard?", ws, task_budget=tb)
    assert clar.new_candidate is not None
    assert clar.new_candidate.candidate_id != prior.candidate_id  # a NEW candidate, not silent
    assert clar.answer_report


def test_clarify_with_no_patch_change_yields_no_new_candidate(tmp_path: Path) -> None:
    blue = FakeBlue(_result("same diff\n"))  # no clarified override -> same diff back
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue)
    prior = adapter.remediate(_brief(), ws, parent_commit="abcdef1234", task_budget=tb)
    clar = adapter.clarify(_brief(), prior, "explain the change", ws, task_budget=tb)
    assert clar.new_candidate is None


def test_revise_carries_the_prior_diff_and_bumps_attempt(tmp_path: Path) -> None:
    blue = FakeBlue(_result("revised diff\n"))
    adapter, _b, _e, ws, tb = _harness(tmp_path, blue)
    prior = adapter.remediate(_brief(), ws, parent_commit="abcdef1234", task_budget=tb)
    revised = adapter.revise(_brief(), prior, "preview route still unguarded", ws, task_budget=tb)
    assert revised.attempt == prior.attempt + 1
    assert "preview route still unguarded" in blue.tasks[-1].report
    assert "PREVIOUS DIFF" in blue.tasks[-1].report


def test_budget_overshoot_settles_reserved_and_records_it(tmp_path: Path) -> None:
    blue = FakeBlue(_result("x\n", tin=400, tout=400))  # 800 spent
    journal = Journal(tmp_path / "game.jsonl", "run1")
    budget = Budget({"blue_tokens": 500}, run_id="run1")
    evidence = EvidenceStore(tmp_path / "ev")
    evidence.put(_REPORT_CONTENT, kind="report", record_id="artex-report-F1")
    adapter = BlueAdapter(blue, journal, budget, evidence)
    ws = tmp_path / "ws"
    ws.mkdir()
    tb = BlueTaskBudget(max_tokens=500, max_tool_calls=40, max_wall_s=900, max_retest_calls=0)
    adapter.remediate(_brief(), ws, parent_commit="abcdef12", task_budget=tb)
    assert budget.committed("blue_tokens") == 500  # settled at the reservation, not 800
    assert any(e.action == "blue_budget_overshoot" for e in journal.entries)
