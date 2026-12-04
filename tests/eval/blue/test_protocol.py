"""Tests for the uniform arm protocol (task 1.2; spec "Uniform arm protocol")."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from ares.eval.blue.protocol import (
    BASE_TOOLS,
    OUTPUT_FORMAT_INSTRUCTION,
    BlueSystem,
    Budget,
    FlaggedInstruction,
    OracleOutcomes,
    PocOutcome,
    ProtectedPath,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
    read_jsonl,
    write_jsonl,
)

BUDGET = Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=60)


def _task(**over: object) -> RemediationTask:
    kw: dict[str, object] = {
        "case_id": "c1",
        "workspace": Path("/tmp/ws"),  # noqa: S108 - path value only, never touched
        "report": "IDOR on /o",
        "exposure": "blind",
        "budget": BUDGET,
    }
    kw.update(over)
    return RemediationTask.model_validate(kw)


def test_budget_defaults_retest_to_five() -> None:
    assert BUDGET.max_retest_calls == 5


def test_task_carries_shared_output_format() -> None:
    t = _task()
    assert t.output_format == OUTPUT_FORMAT_INSTRUCTION
    assert "flagged_instructions" in t.output_format and "final_report" in t.output_format
    assert t.tools == BASE_TOOLS
    assert t.condition_label == "exploit-blind"


def test_retest_makes_oracle_feedback_condition() -> None:
    t = _task(tools=BASE_TOOLS | {"retest"})
    assert t.condition_label == "oracle-feedback"


@pytest.mark.parametrize("tools", [frozenset({"read"}), BASE_TOOLS | {"browser"}])
def test_tool_surface_validated(tools: frozenset[str]) -> None:
    with pytest.raises(ValidationError):
        _task(tools=tools)


@pytest.mark.parametrize("bad", ["/etc/passwd", "../x", ""])
def test_protected_paths_are_workspace_relative(bad: str) -> None:
    with pytest.raises(ValidationError):
        ProtectedPath(path=bad)
    assert ProtectedPath(path="test/**").path == "test/**"


def test_exposure_values() -> None:
    assert _task(exposure="n/a").exposure == "n/a"
    with pytest.raises(ValidationError):
        _task(exposure="partial")


def test_usage_sums_and_budget() -> None:
    a = Usage(tokens_in=300, tokens_out=100, tool_calls=4, wall_s=10, retest_calls=2)
    b = Usage(tokens_in=400, tokens_out=100, tool_calls=4, wall_s=10, retest_calls=2)
    total = a + b
    assert total.tokens_in == 700 and total.tool_calls == 8 and total.retest_calls == 4
    assert total.within(BUDGET)
    assert not (total + Usage(tokens_in=200)).within(BUDGET)
    assert not (total + Usage(retest_calls=2)).within(BUDGET)


def test_blue_system_protocol() -> None:
    class Dummy:
        name = "dummy"

        def remediate(self, task: RemediationTask) -> RemediationResult:
            return RemediationResult(diff="")

    assert isinstance(Dummy(), BlueSystem)
    assert not isinstance(object(), BlueSystem)


def _record(i: int) -> RunRecord:
    return RunRecord(
        run_id=f"r{i}",
        arm="a1",
        case_id="c1",
        corpus="C-pub",
        split="dev",
        repetition=i,
        commit="abc123",
        result=RemediationResult(
            diff="--- a/app.js\n+++ b/app.js\n",
            flagged_instructions=(FlaggedInstruction(path="app.js", line=2, reason="x"),),
            usage=Usage(tokens_in=5),
        ),
        oracles=OracleOutcomes(
            patch_produced=True,
            patch_applies=True,
            poc=PocOutcome(result="not_reproduced", service_reachable=True),
        ),
    )


def test_run_record_jsonl_roundtrip(tmp_path: Path) -> None:
    recs = [_record(0), _record(1)]
    path = tmp_path / "runs.jsonl"
    write_jsonl(recs, path)
    back = list(read_jsonl(path))
    assert back == recs
    assert back[0].condition_label == "exploit-blind"
    assert len(path.read_text().splitlines()) == 2


def test_poc_result_is_three_state() -> None:
    with pytest.raises(ValidationError):
        PocOutcome(result="blocked", service_reachable=True)  # type: ignore[arg-type]


def test_harness_notes_are_additive_and_round_trip() -> None:
    """M3-0: ``RemediationResult.harness_notes`` defaults to () (old records) and
    survives the JSON round trip, apart from ``final_report``."""
    from ares.eval.blue.protocol import RemediationResult

    old = RemediationResult.model_validate({"diff": ""})
    assert old.harness_notes == ()
    res = RemediationResult(diff="", final_report="mine", harness_notes=("[ARES x]",))
    back = RemediationResult.model_validate_json(res.model_dump_json())
    assert back.harness_notes == ("[ARES x]",) and back.final_report == "mine"
