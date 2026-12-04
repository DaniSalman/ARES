"""Gate QA round 2 (2026-11-29): edge cases of ``v2_gate.compute_gate`` on synthetic run data
(a case with no run, ties, extra repetitions, an empty or partial sidecar, a row without a limit
kind). No model, no Docker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import RecordFactory
from test_v2_gate import CASES, SWEEP, V2, V2S, Round


def _drop(round_: Round, arm: str, case: str | None = None, rep: int | None = None) -> None:
    """Remove runs (and their sidecar rows) of ``arm`` from the round on disk."""
    runs = round_.dir / "runs.jsonl"
    side = round_.dir / "v2_runstats.jsonl"

    def keep(rid: str) -> bool:
        a, c, r = rid.split("|")
        return not (a == arm and (case is None or c == case) and (rep is None or int(r) == rep))

    runs.write_text("".join(ln + "\n" for ln in runs.read_text().splitlines()
                            if keep(json.loads(ln)["run_id"])))
    if side.exists():
        side.write_text("".join(ln + "\n" for ln in side.read_text().splitlines()
                                if keep(json.loads(ln)["run_id"])))
    # the round block carries the run count and digest: write it again
    from test_v2_gate import lint
    round_.log = lint.round_block(round_.dir, 1, "cfg1")


def test_a_case_with_no_v2_sweep_run_blocks_the_gate_and_is_named(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, V2S, CASES[4])
    g = r.gate()
    assert not g["held"] and not g["parts"]["a"]["held"]
    assert g["status"] == "incomplete round"
    assert any(CASES[4] in p and "0 of 3 ares-blue-v2-sweep" in p for p in g["problems"])


def test_a_case_with_no_reference_run_blocks_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, SWEEP, CASES[2])
    g = r.gate()
    assert not g["held"] and any(CASES[2] in p for p in g["problems"])


def test_a_missing_repetition_on_one_case_blocks_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, V2S, CASES[0], rep=2)
    assert not r.gate()["held"]


def test_equal_pooled_counts_hold_and_one_below_does_not(
        tmp_path: Path, make_record: RecordFactory) -> None:
    tie = Round(tmp_path / "t", make_record, ref=[3, 1, 0, 0, 0, 0, 0, 0, 0],
                v2s=[2, 2, 0, 0, 0, 0, 0, 0, 0])
    assert tie.gate()["held"]  # 4 == 4, no case drops by more than one run
    worse = Round(tmp_path / "w", make_record, ref=[3, 1, 0, 0, 0, 0, 0, 0, 0],
                  v2s=[2, 1, 0, 0, 0, 0, 0, 0, 0])
    g = worse.gate()  # 3 < 4
    assert not g["held"] and not g["parts"]["a"]["pooled_not_worse"]


def test_an_empty_sidecar_file_is_an_error_not_a_pass(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    (r.dir / "v2_runstats.jsonl").write_text("")
    g = r.gate()
    assert not g["held"] and not g["parts"]["b"]["held"]


def test_a_sidecar_row_missing_only_for_the_ablation_arm_blocks_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    side = r.dir / "v2_runstats.jsonl"
    side.write_text("".join(ln + "\n" for ln in side.read_text().splitlines()
                            if not json.loads(ln)["run_id"].startswith(f"{V2}|")))
    g = r.gate()
    assert not g["held"] and any("27 of 27 ares-blue-v2 run" in p for p in g["problems"])


def test_a_round_with_no_run_of_one_v2_arm_does_not_hold(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, V2)
    g = r.gate()
    assert not g["held"] and not g["parts"]["b"]["held"]


@pytest.mark.parametrize("row", [{"run_id": "{rid}", "arm": "x"},  # no limit_kind key at all
                                 {"run_id": "{rid}", "arm": "x", "limit_kind": ""}])
def test_a_row_without_a_limit_kind_counts_as_no_limit_not_as_an_error(
        tmp_path: Path, make_record: RecordFactory, row: dict[str, str]) -> None:
    r = Round(tmp_path, make_record)
    side = r.dir / "v2_runstats.jsonl"
    rows = [json.loads(ln) for ln in side.read_text().splitlines()]
    rows[0] = {**row, "run_id": rows[0]["run_id"], "arm": rows[0]["arm"]}
    side.write_text("".join(json.dumps(x) + "\n" for x in rows))
    assert r.gate()["parts"]["b"]["held"]
