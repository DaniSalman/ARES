"""``--runstats`` / ``--rotate-arms`` QA round 2 (2026-11-29): the flags change WHEN a run happens
and what is MEASURED, never the task an arm is handed. For every (case, repetition, arm) the
serialised task (report, workspace content, protected paths, exposure, tools, budget) is the same
with the flags and without; the baseline's model request (messages, tools, kwargs) is the same
through the evaluator's wrapper as straight to ``litellm.completion``. Fakes only."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue" / "arms"))

from test_v2_run_order import REC, Rig, rig  # noqa: E402, F401

from ares.eval.blue.v2_runstats import RunStatsConfig  # noqa: E402


def _by_cell(r: Rig) -> dict[tuple[str, str], dict[str, Any]]:
    """(arm, case) -> task signature, with the repetition folded into the key's case part."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    counts: dict[tuple[str, str], int] = {}
    for name, case, sig in r.log:
        n = counts[(name, case)] = counts.get((name, case), 0) + 1
        seen[(name, f"{case}#{n}")] = sig
    return seen


def test_the_task_each_arm_receives_is_identical_with_and_without_the_flags(
        tmp_path: Path, make_case: Any, rig: Rig) -> None:  # noqa: F811
    cases = [make_case("case-a"), make_case("case-b")]
    (tmp_path / "plain").mkdir()
    (tmp_path / "flags").mkdir()
    rig.launch(tmp_path / "plain", cases, repetitions=2)
    plain = _by_cell(rig)
    assert len(plain) == 2 * 2 * len(REC)
    rig.log.clear()
    rig.records.clear()
    rig.launch(tmp_path / "flags", cases, repetitions=2, rotate_arms=True,
               runstats=RunStatsConfig(max_cost_usd=0.5))
    flagged = _by_cell(rig)
    assert flagged.keys() == plain.keys() and flagged == plain
    # the order DID change (the flag does something) while the per-cell content did not
    assert [n for n, _c, _s in rig.log][5:10] != REC  # cell 0 keeps the listed order
    assert (tmp_path / "flags" / "out" / "v2_runstats.jsonl").exists()
    assert not (tmp_path / "plain" / "out" / "v2_runstats.jsonl").exists()


def test_the_baseline_model_request_is_identical_through_the_wrapper(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Mini-swe-agent's own ``_query`` and the injected completion make the same call."""
    pytest.importorskip("minisweagent")
    import litellm
    import test_arm_baseline as tb
    from test_v2_runstats import recorder

    from ares.eval.blue.arms import ArmContext, get_arm
    from ares.eval.blue.protocol import RemediationTask

    def run(wrapped: bool) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        replies = [tb._response("working", [tb.READ_CMD]), tb._response("done", [tb.SUBMIT_CMD])]

        def fake(**kw: Any) -> Any:
            seen.append({k: v for k, v in kw.items()})
            return replies.pop(0)

        base = tmp_path / ("w" if wrapped else "p")
        ws = base / "ws"
        ws.mkdir(parents=True)
        (ws / "app.py").write_text(tb.APP)
        box = tb.BashBox(ws)
        settings: dict[str, Any] = {"trace_dir": base / "tr"}
        monkeypatch.setattr(litellm, "completion", fake)  # what both routes end up calling
        ctx = ArmContext(model_name="deepseek/deepseek-chat", temperature=0.7,
                         sandbox_for=lambda _ws: box, settings=settings)
        rec = recorder(base, ceiling=0.5)
        if wrapped:
            ctx = rec.instrument(ctx)
        task = RemediationTask(case_id="c1", workspace=ws, report="IDOR", exposure="blind",
                               budget=tb.BUDGET)
        arm = get_arm("baseline-harness", ctx)
        if wrapped:
            with rec.measure():
                arm.remediate(task)
        else:
            arm.remediate(task)
        return seen

    assert run(wrapped=False) == run(wrapped=True)
