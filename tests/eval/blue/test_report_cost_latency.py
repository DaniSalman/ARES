"""Cost and latency per arm/condition, and spend vs cap (add-agentops-devsecops-deploy 1.3).

Synthetic records and traces only: no model, no sandbox.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import RecordFactory, reproduced

from ares.eval.blue.protocol import RunRecord, Usage, write_jsonl
from ares.eval.blue.report import (
    ReportInputs,
    ledger_spend,
    load_llm_latencies,
    percentile,
    recompute,
    render_markdown,
    resolve_trace,
    spend_block,
    summarize,
)
from ares.eval.blue.trace import NormalizedTrace, TraceEvent


def _trace(path: Path, durations: list[float]) -> Path:
    events = []
    for i, d in enumerate(durations):
        events.append(TraceEvent(step=2 * i, ts=1000.0 + i, duration_s=d, kind="llm_call"))
        events.append(TraceEvent(step=2 * i + 1, ts=1000.5 + i, duration_s=99.0,
                                 kind="tool_call", tool="read", tool_kind="read"))
    NormalizedTrace(run_id="x", arm="arm-x", events=tuple(events)).write(path)
    return path


def _records(make_record: RecordFactory, traces: dict[str, str]) -> list[RunRecord]:
    """Four runs of one condition: walls 10/20/30/40 s, costs 0.01..0.04, 3 strict fixes."""
    out = []
    for i, (wall, cost) in enumerate([(10.0, 0.01), (20.0, 0.02), (30.0, 0.03), (40.0, 0.04)]):
        rid = f"r{i}"
        over = {"oracles": {"poc": reproduced()}} if i == 3 else {}
        out.append(make_record(
            rid, case_id=f"c{i % 2}", base="001", cost_usd=cost,
            result={"usage": Usage(tokens_in=1000 * (i + 1), tokens_out=100, tokens_cached=50,
                                   llm_calls=2, wall_s=wall),
                    "trace_path": traces.get(rid, "")}, **over))
    return out


def test_percentile_is_linear_between_ranks() -> None:
    assert percentile([], 50) is None
    assert percentile([7.0], 95) == 7.0
    assert percentile([10, 20, 30, 40], 50) == 25.0
    assert percentile([10, 20, 30, 40], 95) == pytest.approx(38.5)
    assert percentile([3, 1, 2], 50) == 2.0  # order-independent


def test_cost_latency_block_on_synthetic_runs(make_record: RecordFactory,
                                              tmp_path: Path) -> None:
    t0 = _trace(tmp_path / "t0.jsonl", [1.0, 2.0])
    t1 = _trace(tmp_path / "t1.jsonl", [3.0, 4.0])
    recs = _records(make_record, {"r0": str(t0), "r1": str(t1), "r2": str(tmp_path / "gone")})
    lat = load_llm_latencies(recs)
    assert lat == {"r0": [1.0, 2.0], "r1": [3.0, 4.0]}  # tool spans and missing traces left out
    s = summarize(recs, ReportInputs(llm_latencies_s=lat, spend_usd=0.12, spend_cap_usd=1.70))
    (cond,) = s["conditions"]
    cl = cond["cost_latency"]
    assert cl["runs"] == 4
    assert cl["wall_s"] == {"p50": 25.0, "p95": 38.5}
    assert cl["llm_latency_s"] == {"p50": 2.5, "p95": pytest.approx(3.85), "n_calls": 4,
                                   "runs_with_trace": 2}
    assert cl["tokens"] == {"in": 10000, "out": 400, "cached": 200, "per_run_mean": 2600.0}
    assert cl["cost_usd"]["total"] == pytest.approx(0.10)
    assert cl["cost_usd"]["per_run_mean"] == pytest.approx(0.025)
    assert cl["cost_usd"]["p50"] == pytest.approx(0.025)
    assert cl["cost_usd"]["p95"] == pytest.approx(0.0385)
    assert cl["cost_per_strict_fix"] == pytest.approx(0.10 / 3)  # run r3 still reproduces
    assert s["spend"] == {"ledger": "this --out directory", "spent_usd": 0.12,
                          "cap_usd": 1.70, "remaining_usd": 1.58,
                          "fraction_used": pytest.approx(0.0706, abs=1e-4)}
    md = render_markdown(s)
    section = md.split("## Cost and latency")[1].split("## Emitted tests")[0]
    assert ("$0.1200 spent of a $1.7000 cap ($1.5800 left, 7.1% used) "
            "(ledger: this --out directory)") in section
    assert "25.000/38.500" in section and "2.500/3.850" in section and "4 (2/4)" in section
    assert "$0.0250/$0.0250/$0.0385" in section and "$0.0333" in section


def test_no_traces_no_ledger_no_cap(make_record: RecordFactory) -> None:
    s = summarize(_records(make_record, {}))
    cl = s["conditions"][0]["cost_latency"]
    assert cl["llm_latency_s"] == {"p50": None, "p95": None, "n_calls": 0, "runs_with_trace": 0}
    assert s["spend"] == {"ledger": None, "spent_usd": None, "cap_usd": None, "remaining_usd": None,
                          "fraction_used": None}
    assert "Spend vs cap: n/a (no spend ledger)" in render_markdown(s)
    assert spend_block(ReportInputs(spend_usd=0.5)) == {
        "ledger": "this --out directory", "spent_usd": 0.5, "cap_usd": None,
        "remaining_usd": None, "fraction_used": None}
    assert "(no cap set)" in render_markdown(summarize(_records(make_record, {}),
                                                       ReportInputs(spend_usd=0.5)))


def test_trace_resolution_falls_back_to_the_out_dir(tmp_path: Path) -> None:
    (tmp_path / "traces").mkdir()
    t = _trace(tmp_path / "traces" / "run.jsonl", [1.0])
    assert resolve_trace("", tmp_path) is None
    assert resolve_trace(str(t), None) == t
    assert resolve_trace("traces/run.jsonl", tmp_path) == tmp_path / "traces" / "run.jsonl"
    # A path recorded under another working directory still resolves by file name.
    assert resolve_trace("/elsewhere/eval-out/traces/run.jsonl", tmp_path) == t


def test_recompute_reads_the_ledger_traces_and_cap(make_record: RecordFactory,
                                                   tmp_path: Path) -> None:
    out = tmp_path / "eval"
    (out / "traces").mkdir(parents=True)
    _trace(out / "traces" / "t0.jsonl", [0.5, 1.5])
    recs = _records(make_record, {"r0": "/old/cwd/traces/t0.jsonl"})
    write_jsonl(recs, out / "runs.jsonl")
    (out / "spend.jsonl").write_text("".join(
        json.dumps({"run_id": r.run_id, "attempt": 1, "cost_usd": r.cost_usd}) + "\n"
        for r in recs) + json.dumps({"run_id": "r9", "attempt": 1, "cost_usd": 0.005}) + "\n")
    assert ledger_spend(out) == pytest.approx(0.105)
    assert ledger_spend(tmp_path) is None
    paths = recompute(out / "runs.jsonl", tmp_path / "re", spend_cap_usd=0.15)
    s = json.loads(paths["summary_json"].read_text())
    assert s["spend"]["spent_usd"] == pytest.approx(0.105)
    assert s["spend"]["cap_usd"] == 0.15
    assert s["conditions"][0]["cost_latency"]["llm_latency_s"]["runs_with_trace"] == 1
    assert s["conditions"][0]["cost_latency"]["llm_latency_s"]["p50"] == 1.0


def test_traffic_errors_are_reported_next_to_the_funnel(make_record: RecordFactory) -> None:
    """Decided 2026-11-24: traffic_errors is descriptive; F5 stays probes-only."""
    from ares.eval.blue.metrics import funnel

    recs = [make_record("r0", traffic_errors=0), make_record("r1", traffic_errors=3),
            make_record("r2")]
    assert funnel(recs[1]).f5  # a mismatch does not fail F5
    s = summarize(recs)
    assert s["conditions"][0]["traffic_errors"] == {"runs_with_errors": 1,
                                                    "runs_with_traffic": 2, "total": 3}
    md = render_markdown(s)
    assert "legit_traffic status mismatches during the F5 window" in md
    assert ": 1/2 runs, 3 replies" in md
