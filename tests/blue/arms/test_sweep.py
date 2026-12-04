"""``ares-blue-sweep`` (task 4.3): sweep queries, the triage contract, same-bug patching.

Spec "Candidate arms": sweep is phased plus a Sweep phase that must triage every
pattern hit and patch every ``same-bug`` hit. Scripted FakeLLM only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from armkit import SUBMIT, TracerSpy, make_task, offered
from bluefakes import calls

from ares.blue.arms import ArmDeps
from ares.blue.arms.sweep import SweepArm
from ares.blue.loop import FakeLLM
from ares.eval.blue.protocol import BlueSystem

# two `return doc` sinks 14 lines apart (outside each other's +-5 window)
LINES = ["def get(doc, user):", "    return doc", *[f"# filler {i}" for i in range(12)],
         "def put(doc, user, body):", "    return doc", "", "def ok():", "    return 1"]
APP = "\n".join(LINES) + "\n"
FILES = {"app.py": APP, "tests/test_app.py": "def test_a():\n    assert 1\n"}

LOCALIZE = ("finish_localize", {"sink_hypotheses": [
    {"file": "app.py", "symbol": "get", "evidence": "no owner check"}]})
ROOT = ("finish_root_cause", {"invariant": "owner only", "pattern": "return doc"})
QUERY = ("sweep_query", {"regex": r"return doc\b", "glob": "*.py"})
VERIFY = ("finish_verify", {"verify_log": "ok"})


def _t(line: int, verdict: str) -> dict[str, Any]:
    return {"file": "app.py", "line": line, "verdict": verdict, "evidence": "e"}


def _fix(line: int) -> tuple[str, dict[str, Any]]:
    old = LINES[line - 2] + "\n" + LINES[line - 1] + "\n"
    new = LINES[line - 2] + "\n    return doc if doc.owner == user else None\n"
    return ("edit", {"path": "app.py", "old": old, "new": new})


def _arm(llm: FakeLLM, tmp: Path) -> SweepArm:
    return SweepArm(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "traces"))


def _tool_results(llm: FakeLLM) -> list[str]:
    return [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"]


def test_sweep_is_a_blue_system(tmp_path: Path) -> None:
    arm = _arm(FakeLLM([]), tmp_path)
    assert isinstance(arm, BlueSystem) and arm.name == "ares-blue-sweep"


def test_untriaged_hit_blocks_the_sweep_exit(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    spy = TracerSpy(monkeypatch)
    task, _ = make_task(tmp_path, files=FILES)
    script = [calls(LOCALIZE), calls(ROOT),
              calls(("finish_sweep", {"triage": []})),          # no query yet
              calls(QUERY),
              calls(("finish_sweep", {"triage": [_t(2, "same-bug")]})),   # line 16 missing
              calls(("finish_sweep", {"triage": [_t(2, "same-bug"), _t(16, "safe")]})),
              calls(_fix(2)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    results = _tool_results(llm)
    assert "run at least one sweep_query" in results[2]
    assert results[3].startswith("2 hit(s)")
    assert "1 sweep hit(s) are not triaged: app.py:16" in results[4]
    assert results[5].startswith("sweep triage recorded")
    assert offered(llm.calls[2][1]) == {"read", "search", "sweep_query", "finish_sweep"}
    assert res.finding_verdict == "fixed"
    triage = json.loads(spy.tool_attrs("finish_sweep")[-1]["ares.triage"])
    assert [(t["line"], t["verdict"]) for t in triage] == [(2, "same-bug"), (16, "safe")]
    notes = "\n".join(res.harness_notes)
    assert "[ARES sweep triage]" in notes and '"safe"' in notes
    assert "[ARES" not in res.final_report  # M3-0: never in the agent's words


def test_hits_come_from_the_harness_not_the_model(tmp_path: Path) -> None:
    """Hits the query never returned are not required; every returned hit is."""
    task, _ = make_task(tmp_path, files=FILES)
    narrow = ("sweep_query", {"regex": r"^def put", "glob": "*.py"})
    script = [calls(LOCALIZE), calls(ROOT), calls(narrow),
              calls(("finish_sweep", {"triage": [_t(15, "unsure")]})),
              calls(_fix(2)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    res = _arm(FakeLLM(script), tmp_path).remediate(task)
    assert res.finding_verdict == "fixed"  # line 2 (never a hit) needed no triage


def test_unpatched_same_bug_hit_blocks_patch(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, files=FILES)
    both = {"triage": [_t(2, "same-bug"), _t(16, "same-bug")]}
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY), calls(("finish_sweep", both)),
              calls(_fix(2)), calls("finish_patch"),          # line 16 still unpatched
              calls(_fix(16)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    results = _tool_results(llm)
    refusal = results[5]
    assert "refused" in refusal and "app.py:16" in refusal and "app.py:2" not in refusal
    assert results[7].startswith("patch artefact recorded")
    assert res.finding_verdict == "fixed" and res.diff.count("doc.owner") == 2


def test_safe_and_unsure_hits_need_no_patch(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, files=FILES)
    mixed = {"triage": [_t(2, "same-bug"), _t(16, "unsure")]}
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY), calls(("finish_sweep", mixed)),
              calls(_fix(2)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    assert _tool_results(llm)[5].startswith("patch artefact recorded")
    assert res.finding_verdict == "fixed" and res.diff.count("doc.owner") == 1


def test_sweep_phase_order(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, files=FILES)
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY),
              calls(("finish_sweep", {"triage": [_t(2, "safe"), _t(16, "safe")]})),
              calls(_fix(2)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    _arm(llm, tmp_path).remediate(task)
    briefs = [m["content"].split(".")[0] for m in llm.calls[-1][0]
              if m["role"] == "user" and m["content"].startswith("Phase")]
    assert briefs == ["Phase 1: Localize", "Phase 2: Root-cause", "Phase 3: Sweep",
                      "Phase 4: Patch", "Phase 5: Verify", "Phase 6: Report"]


# ------------------------------------------------------------------ M2-fix V10 / V15


def _resolve(hit: str, by: str) -> tuple[str, dict[str, Any]]:
    return ("finish_patch", {"resolved_elsewhere": [
        {"hit": hit, "by": by, "justification": "both handlers go through get()"}]})


def test_a_same_bug_hit_can_be_resolved_by_a_change_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V10: the model names the changed line that resolves the hit, with a reason; a
    line outside every changed hunk is refused; both are recorded."""
    spy = TracerSpy(monkeypatch)
    task, _ = make_task(tmp_path, files=FILES)
    both = {"triage": [_t(2, "same-bug"), _t(16, "same-bug")]}
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY), calls(("finish_sweep", both)),
              calls(_fix(2)),
              calls(_resolve("app.py:16", "app.py:10")),     # line 10 is not changed
              calls(_resolve("app.py:16", "app.py:2")),
              calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    res = _arm(llm, tmp_path).remediate(task)
    results = _tool_results(llm)
    assert "refused" in results[5] and "app.py:10 is not a line in a changed hunk" in results[5]
    assert results[6].startswith("patch artefact recorded")
    art = json.loads(spy.tool_attrs("finish_patch")[-1]["ares.artefact"])
    assert art["resolved_elsewhere"] == [{"hit": "app.py:16", "by": "app.py:2",
                                          "justification": "both handlers go through get()"}]
    assert any("sweep resolved elsewhere" in n for n in res.harness_notes)
    assert res.finding_verdict == "fixed" and res.diff.count("doc.owner") == 1


def test_resolved_elsewhere_must_name_an_unpatched_same_bug_hit(tmp_path: Path) -> None:
    task, _ = make_task(tmp_path, files=FILES)
    one = {"triage": [_t(2, "same-bug"), _t(16, "safe")]}
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY), calls(("finish_sweep", one)),
              calls(_fix(2)), calls(_resolve("app.py:16", "app.py:2")),
              calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    llm = FakeLLM(script)
    _arm(llm, tmp_path).remediate(task)
    assert "app.py:16 is not an unpatched same-bug hit" in _tool_results(llm)[5]


def test_the_sweep_artefact_records_capped_truncated_and_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """V15: a capped query is recorded on the finish_sweep artefact."""
    import ares.blue.tools.fs as fs

    monkeypatch.setattr(fs, "MAX_SEARCH_HITS", 1)
    spy = TracerSpy(monkeypatch)
    task, _ = make_task(tmp_path, files=FILES)
    script = [calls(LOCALIZE), calls(ROOT), calls(QUERY),
              calls(("finish_sweep", {"triage": [_t(2, "same-bug")]})),
              calls(_fix(2)), calls("finish_patch"), calls(VERIFY), calls(SUBMIT)]
    _arm(FakeLLM(script), tmp_path).remediate(task)
    art = json.loads(spy.tool_attrs("finish_sweep")[-1]["ares.artefact"])
    assert art["capped"] is True and art["truncated"] is False and art["partial"] is False
    assert art["hits"] == 1
