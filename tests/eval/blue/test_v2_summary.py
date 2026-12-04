"""``labs/blue/tools/v2_summary.py`` (task 6.2): the secondary metrics by ONE definition for all
five arms. Synthetic records and traces; no model, no p-value."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import RecordFactory, reproduced

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.protocol import Usage
from ares.eval.blue.trace import FileSpan, NormalizedTrace, TraceEvent

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "v2_summary.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("v2_summary_under_test", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_summary_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


vs = _load()


def ev(step: int, tool: str, args: dict[str, Any], *, kind: str = "other", ts: float | None = None,
       read: tuple[tuple[str, int, int], ...] = (), edited: tuple[str, ...] = (),
       dur: float = 1.0) -> TraceEvent:
    return TraceEvent(
        step=step, ts=float(step) * 2.0 if ts is None else ts, duration_s=dur, kind="tool_call",
        tool=tool, tool_kind=kind, args=args,  # type: ignore[arg-type]
        files_read=tuple(FileSpan(path=p, start=a, end=b) for p, a, b in read),
        files_edited=tuple(FileSpan(path=p) for p in edited))


def trace(arm: str, *events: TraceEvent) -> NormalizedTrace:
    llm = TraceEvent(step=0, ts=0.0, duration_s=1.0, kind="llm_call")
    return NormalizedTrace(run_id=f"{arm}-run", arm=arm, events=(llm, *events))


# --- the one arm-agnostic definition of a repeated and a useless call -----------------


def test_the_same_repeated_command_counts_the_same_in_a_baseline_and_a_v2_shaped_trace() -> None:
    base = trace("baseline-harness",
                 ev(1, "bash", {"command": "dotnet build App.sln 2>&1 | tail -5"}),
                 ev(2, "bash", {"command": "dotnet build  App.sln"}),
                 ev(3, "bash", {"command": "ls"}), ev(4, "bash", {"command": "ls"}))
    v2 = trace("ares-blue-v2",
               ev(1, "shell", {"cmd": "dotnet build App.sln", "timeout": 60.0}),
               ev(2, "shell", {"cmd": "dotnet build App.sln 2>&1 | head -3", "timeout": 60.0}),
               ev(3, "shell", {"cmd": "ls", "timeout": 60.0}),
               ev(4, "shell", {"cmd": "ls", "timeout": 60.0}))
    assert vs.call_counts(base) == vs.call_counts(v2) == (2, 2)


def test_an_edit_or_a_state_changing_command_starts_a_new_epoch() -> None:
    t = trace("x",
              ev(1, "shell", {"cmd": "make test"}),
              ev(2, "edit", {"path": "a.py", "old": "x", "new": "y"}, kind="edit",
                 edited=("a.py",)),
              ev(3, "shell", {"cmd": "make test"}),       # after an edit: not a repeat
              ev(4, "shell", {"cmd": "pip install x"}),   # not read-only: a new epoch
              ev(5, "shell", {"cmd": "make test"}),       # not a repeat either
              ev(6, "shell", {"cmd": "make test"}))       # a repeat
    assert vs.call_counts(t) == (1, 1)


def test_a_read_only_call_does_not_end_the_epoch_and_a_no_op_edit_is_useless() -> None:
    t = trace("x",
              ev(1, "shell", {"cmd": "pytest -q"}),
              ev(2, "shell", {"cmd": "ls src"}),
              ev(3, "shell", {"cmd": "pytest -q"}),       # repeated: ls changed nothing
              ev(4, "edit", {"path": "a.py", "old": "same", "new": "same"}, kind="edit"))
    assert vs.call_counts(t) == (1, 2)  # the no-op edit is useless, not repeated


def test_a_reread_of_a_range_already_read_in_full_is_useless() -> None:
    t = trace("x",
              ev(1, "read", {"path": "a.py", "start": 1, "end": 40}, kind="read",
                 read=(("a.py", 1, 40),)),
              ev(2, "read", {"path": "a.py", "start": 10, "end": 20}, kind="read",
                 read=(("a.py", 10, 20),)),               # covered: useless
              ev(3, "read", {"path": "a.py", "start": 30, "end": 60}, kind="read",
                 read=(("a.py", 30, 60),)),               # partly new: fine
              ev(4, "edit", {"path": "a.py", "old": "a", "new": "b"}, kind="edit",
                 edited=("a.py",)),
              ev(5, "read", {"path": "a.py", "start": 10, "end": 20}, kind="read",
                 read=(("a.py", 10, 20),)))               # after an edit: fine again
    assert vs.call_counts(t) == (0, 1)


def test_covered_ranges_union_adjacent_spans() -> None:
    assert vs._covered([(1, 10), (11, 20)], 5, 18)
    assert not vs._covered([(1, 10), (12, 20)], 5, 18)
    assert not vs._covered([], 1, 1)


def test_the_first_edit_is_the_first_call_that_changed_a_file_in_any_arm() -> None:
    ares = trace("a", ev(1, "read", {}, kind="read"),
                 ev(2, "edit", {"old": "a", "new": "b"}, kind="edit", edited=("a.py",), dur=2.0))
    base = trace("b", ev(1, "bash", {"command": "cat a.py"}),
                 ev(2, "bash", {"command": "sed -i s/a/b/ a.py"}, edited=("a.py",), dur=2.0))
    assert vs.first_edit(ares) == vs.first_edit(base) == (6.0, 2)
    assert vs.first_edit(trace("c", ev(1, "read", {}, kind="read"))) is None
    assert vs.first_edit(NormalizedTrace(run_id="r", arm="c")) is None


# --- per-run and per-arm metrics ------------------------------------------------------


def test_run_metrics_cover_time_calls_tokens_cost_and_the_time_split(
        make_record: RecordFactory) -> None:
    rec = make_record("r1", arm="a", result={"usage": Usage(
        tool_calls=12, tokens_in=1000, tokens_out=100, tokens_cached=400, wall_s=50.0)},
                      cost_usd=0.02)
    t = trace("a", ev(1, "edit", {"old": "a", "new": "b"}, edited=("a.py",)),
              ev(2, "shell", {"cmd": "ls"}), ev(3, "shell", {"cmd": "ls"}))
    side = {"wall_s": 48.0, "model_s": 30.0, "tool_s": 10.0, "other_s": 8.0}
    m = vs.run_metrics(rec, t, side)
    assert m["time_to_fix_s"] == 48.0 and m["time_to_fix_no_model_s"] == 18.0
    assert m["tool_calls"] == 12 and (m["tokens_in"], m["tokens_out"], m["tokens_cached"]) == (
        1000.0, 100.0, 400.0)
    assert m["cost_usd"] == 0.02 and (m["model_s"], m["tool_s"], m["other_s"]) == (
        30.0, 10.0, 8.0)
    assert m["repeated_calls"] == 1 and m["useless_calls"] == 1 and m["first_edit_call"] == 1.0


def test_time_to_fix_is_undefined_for_a_run_that_did_not_fix(make_record: RecordFactory) -> None:
    rec = make_record("r2", arm="a", oracles={"poc": reproduced()})
    m = vs.run_metrics(rec, None, {"wall_s": 99.0, "model_s": 9.0})
    assert m["time_to_fix_s"] is None and m["time_to_fix_no_model_s"] is None
    assert m["repeated_calls"] is None and m["first_edit_s"] is None  # no trace: not measured
    nomodel = vs.run_metrics(make_record("r3", arm="a"), None, {"wall_s": 7.0})
    assert nomodel["time_to_fix_s"] == 7.0 and nomodel["time_to_fix_no_model_s"] is None


def test_the_summary_is_median_and_iqr_per_arm_and_stratum_with_no_p_value(
        make_record: RecordFactory) -> None:
    recs = []
    for i, cost in enumerate((0.01, 0.02, 0.03, 0.10)):
        recs.append(make_record(f"b{i}", arm="baseline-harness", case_id=f"htb-c{i}",
                                cost_usd=cost))
    recs.append(make_record("p0", arm="baseline-harness", case_id="priv-case1", cost_usd=0.5,
                            oracles={"poc": reproduced()}))
    recs.append(make_record("v0", arm="ares-blue-v2", case_id="htb-c0", cost_usd=0.04,
                            result={"budget_exhausted": True}))
    side = {"v0": {"limit_kind": "time", "wall_s": 5.0}}
    s = vs.summarise(recs, {}, side)
    pub = s["baseline-harness"]["public"]["cost_usd"]
    assert (pub["n"], pub["median"]) == (4, 0.025)
    assert (pub["q1"], pub["q3"]) == pytest.approx((0.0175, 0.0475))
    assert s["baseline-harness"]["private"]["cost_usd"]["median"] == 0.5
    assert s["baseline-harness"]["all"]["cost_usd"]["n"] == 5
    assert s["baseline-harness"]["fixes"]["strict_fix"] == 4
    assert s["baseline-harness"]["fixes"]["cost_per_strict_fix"] == pytest.approx(0.66 / 4)
    assert s["ares-blue-v2"]["limit"] == {"runs": 1, "by_kind": {"time": 1}, "share": 1.0}
    text = vs.render(s)
    assert "p =" not in text and "p-value" not in text and "claim" in text.splitlines()[0]
    assert "median [q1, q3]" in text and "baseline-harness" in text and "ares-blue-v2" in text


def test_without_a_sidecar_the_arms_budget_flag_is_the_limit_signal(
        make_record: RecordFactory) -> None:
    recs = [make_record("a", arm="x", result={"budget_exhausted": True}),
            make_record("b", arm="x")]
    s = vs.summarise(recs, {}, {})
    assert s["x"]["limit"]["by_kind"] == {"budget": 1} and s["x"]["limit"]["share"] == 0.5


def test_the_cli_reads_runs_traces_and_the_sidecar(
        tmp_path: Path, make_record: RecordFactory, capsys: pytest.CaptureFixture[str]) -> None:
    t = trace("ares-blue-v2", ev(1, "edit", {"old": "a", "new": "b"}, edited=("a.py",)))
    tpath = tmp_path / "t.jsonl"
    t.write(tpath)
    rec = make_record("r1", arm="ares-blue-v2", result={"trace_path": str(tpath)})
    (tmp_path / "runs.jsonl").write_text(rec.model_dump_json() + "\n", encoding="utf-8")
    (tmp_path / "v2_runstats.jsonl").write_text(
        '{"run_id": "r1", "arm": "ares-blue-v2", "wall_s": 12.0, "model_s": 5.0, '
        '"tool_s": 3.0, "other_s": 4.0, "limit_kind": null}\n', encoding="utf-8")
    assert vs.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "time_to_fix_s" in out and "first_edit_call" in out and "other_s" in out
    assert "limit stops: 0/1 (0%)" in out
