"""A tuning round counts only when it covers every exposed dev case and every required run: all
repetitions of ``ares-blue-v2`` and ``ares-blue-v2-sweep`` in the round, and of the frozen
``ares-blue-sweep`` among the dev runs. Otherwise the gate reports "incomplete round": neither
held nor failed (QA round 2, low finding). Synthetic run data; no model, no Docker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import RecordFactory
from test_v2_gate import CASES, PASS, SWEEP, V2, V2S, Round, fz, gate, lint


def _drop(r: Round, arm: str, case: str | None = None, rep: int | None = None) -> None:
    runs, side = r.dir / "runs.jsonl", r.dir / "v2_runstats.jsonl"

    def keep(rid: str) -> bool:
        a, c, n = rid.split("|")
        return not (a == arm and (case is None or c == case) and (rep is None or int(n) == rep))

    runs.write_text("".join(ln + "\n" for ln in runs.read_text().splitlines()
                            if keep(json.loads(ln)["run_id"])))
    side.write_text("".join(ln + "\n" for ln in side.read_text().splitlines()
                            if keep(json.loads(ln)["run_id"])))
    r.log = lint.round_block(r.dir, 1, "cfg1")


def _is_incomplete(g: dict[str, object]) -> bool:
    parts = g["parts"]
    assert isinstance(parts, dict)
    return (g["status"] == "incomplete round" and g["held"] is False and g["complete"] is False
            and all(parts[k]["held"] is None for k in "abc"))


@pytest.mark.parametrize("arm", [V2, V2S, SWEEP])
def test_one_missing_repetition_of_any_required_arm_is_an_incomplete_round(
        tmp_path: Path, make_record: RecordFactory, arm: str) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, arm, CASES[5], rep=1)
    g = r.gate()
    assert _is_incomplete(g)
    assert any(f"case {CASES[5]}: 2 of 3 {arm} run(s)" in p for p in g["problems"])
    assert not any("(a):" in p or "(b):" in p for p in g["problems"])  # no pass/fail verdict


@pytest.mark.parametrize("arm", [V2, V2S, SWEEP])
def test_a_whole_arm_missing_from_the_round_is_incomplete_for_every_dev_case(
        tmp_path: Path, make_record: RecordFactory, arm: str) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, arm)
    g = r.gate()
    assert _is_incomplete(g)
    assert sum(f"0 of 3 {arm} run(s)" in p for p in g["problems"]) == len(CASES)


def test_a_dev_case_with_no_run_at_all_is_incomplete_and_named(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """The nine are the REGISTERED dev cases: a round that ran only eight of them is incomplete
    even though every case it did run has all its repetitions."""
    r = Round(tmp_path, make_record)
    for arm in (V2, V2S, SWEEP):
        _drop(r, arm, CASES[8])
    g = r.gate()
    assert _is_incomplete(g)
    assert [p for p in g["problems"] if CASES[8] in p] != []
    ok = gate.compute_gate([r.dir], r.log, tool_tests=lambda: PASS, dev_cases=CASES[:8])
    assert ok["held"] and ok["status"] == "held"  # the same data against an eight-case register


def test_an_incomplete_round_is_neither_held_nor_failed_even_when_the_data_would_fail(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """A regression is not reported as a failure while the round is incomplete: parts (a) to (c)
    are not computed at all."""
    r = Round(tmp_path, make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
              v2s=[0, 0, 0, 0, 0, 0, 0, 0, 0], hits_s=9)
    _drop(r, V2, CASES[1], rep=0)
    g = r.gate()
    assert _is_incomplete(g) and g["status"] != "not held"
    lines = gate.describe(g)
    assert all("NOT met" not in ln for ln in lines if ln.startswith(("(a)", "(b)", "(c)")))
    assert any(ln.startswith("(a) incomplete round") for ln in lines)


def test_the_complete_round_is_judged_as_before(tmp_path: Path,
                                                make_record: RecordFactory) -> None:
    held = Round(tmp_path / "h", make_record).gate()
    assert held["status"] == "held" and held["complete"] and held["held"]
    bad = Round(tmp_path / "b", make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
                v2s=[1, 3, 3, 3, 0, 0, 0, 0, 0]).gate()
    assert bad["status"] == "not held" and bad["complete"] and not bad["held"]


def test_a_failing_part_d_on_a_complete_round_is_not_held_not_incomplete(
        tmp_path: Path, make_record: RecordFactory) -> None:
    g = Round(tmp_path, make_record).gate(tests=lambda: (False, "1 failed"))
    assert g["status"] == "not held" and g["complete"]


def test_a_case_outside_the_dev_register_in_the_round_blocks_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    g = gate.compute_gate([r.dir], r.log, tool_tests=lambda: PASS, dev_cases=CASES[:8])
    assert not g["held"] and g["status"] == "not held"
    assert any(f"case {CASES[8]} is in the round but is not an exposed dev case" in p
               for p in g["problems"])


def test_the_reference_may_come_from_an_earlier_round_directory(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """Rounds 2 and 3 reuse round 1's reference: complete when it is among the dev runs, incomplete
    (not failed) when it is not."""
    from test_v2_gate import _runs_for, _write

    r1 = Round(tmp_path / "r1", make_record)
    s, ss = _runs_for(make_record, V2S, [2] * 9)
    p, ps = _runs_for(make_record, V2, [2] * 9)
    d2 = _write(tmp_path / "r2", [*s, *p], {**ss, **ps})
    log = lint.round_block(r1.dir, 1, "c1") + "\n" + lint.round_block(d2, 2, "c2")
    both = gate.compute_gate([r1.dir, d2], log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert both["status"] == "held"
    only = gate.compute_gate([d2], log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert _is_incomplete(only)


def test_the_freeze_refuses_an_incomplete_round_as_incomplete(
        tmp_path: Path, make_record: RecordFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from test_v2_gate import _freeze_repo

    monkeypatch.setattr(sys.modules["v2_gate"], "run_tool_tests", lambda repo=None, **kw: PASS)
    repo = _freeze_repo(tmp_path)
    r = Round(tmp_path / "x", make_record)
    _drop(r, V2S, CASES[2], rep=0)
    problems = fz.write_frozen(repo, dev_run_dirs=[r.dir], commit="a" * 40, clean=True,
                               log_text=r.log, dev_cases=CASES)
    assert any("is an incomplete round" in p and "neither held nor failed" in p for p in problems)
    assert not any("did not hold" in p for p in problems)
    assert not (repo / fz.FROZEN).exists()


def test_the_cli_exits_2_for_an_incomplete_round_and_1_for_a_failed_one(
        tmp_path: Path, make_record: RecordFactory, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    r = Round(tmp_path, make_record)
    _drop(r, V2S, CASES[2], rep=0)
    log = tmp_path / "log.md"
    log.write_text(r.log)
    monkeypatch.setattr(gate.v2_lint, "DEV_LOG", log)
    monkeypatch.setattr(gate, "default_dev_cases", lambda *a, **k: CASES)
    assert gate.main(["--dev-runs", str(r.dir), "--no-tests"]) == 2
    assert "GATE INCOMPLETE ROUND" in capsys.readouterr().out
    ok = Round(tmp_path / "ok", make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
               v2s=[1, 3, 3, 3, 0, 0, 0, 0, 0])
    log.write_text(ok.log)
    assert gate.main(["--dev-runs", str(ok.dir), "--no-tests"]) == 1
    assert "GATE NOT HELD" in capsys.readouterr().out


# --- where the dev cases come from ---------------------------------------------------------------


def test_the_default_dev_cases_are_the_registered_exposed_dev_variants(tmp_path: Path) -> None:
    pub = tmp_path / "manifest.yaml"
    pub.write_text("cases:\n- {id: a-jr, split: dev}\n- {id: a, split: test}\n"
                   "- {id: owasp-001, split: dev}\n- {id: b-jr, split: dev}\n")
    priv = tmp_path / "private.yaml"
    priv.write_text("cases:\n  - {id: pc-0, split: dev}\n  - {id: pc-1, split: test}\n")
    assert gate.default_dev_cases(pub, priv) == ["a-jr", "b-jr", "pc-0"]


def test_the_real_registers_name_nine_dev_cases_all_exposed_variants() -> None:
    cases = gate.default_dev_cases()
    assert len(cases) == 9 and len(set(cases)) == 9
    assert sum(c.endswith("-jr") for c in cases) == 5  # the public REAL-JR variants
    assert not set(cases) & lint.exposed_ids()  # a dev variant is not the exposed original


def test_a_missing_dev_register_makes_the_round_incomplete_not_held(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    g = gate.compute_gate([r.dir], r.log, tool_tests=lambda: PASS, dev_cases=[])
    assert g["status"] == "incomplete round" and not g["held"]
