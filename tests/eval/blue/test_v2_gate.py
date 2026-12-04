"""The v2 freeze gate computed from the run data (task 8.1): ``labs/blue/tools/v2_gate.py`` and
its use by ``v2_freeze.py write``. Synthetic run records and sidecars; no model, no Docker.

The gate used to be a hand-written ``"gate_held": true`` in the dev log; nothing checked it. Every
part, (a) to (e) of design §10.2, is now computed from ``runs.jsonl``, ``v2_runstats.jsonl`` and
the round blocks, and a round block's own flag is not read."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import RecordFactory, reproduced

from ares.eval.blue.cases import REPO_ROOT

TOOLS = REPO_ROOT / "labs" / "blue" / "tools"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_gate_test", TOOLS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{name}_gate_test"] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load("v2_gate")
fz = _load("v2_freeze")
lint = sys.modules["v2_lint"]

SWEEP, V2, V2S, BASE = "ares-blue-sweep", "ares-blue-v2", "ares-blue-v2-sweep", "baseline-harness"
CASES = [f"dev-case-{i}" for i in range(9)]
PASS = (True, "400 passed in 12.00s")
FAIL = (False, "2 failed, 398 passed in 12.00s")


Side = dict[str, dict[str, Any]]


def _runs_for(make_record: RecordFactory, arm: str, ks: list[int], *,
              tamper: frozenset[str] = frozenset(), time_hits: int = 0
              ) -> tuple[list[Any], Side]:
    """Records of ``arm`` (3 repetitions per case, ``ks[i]`` of them strict fixes) and their
    sidecar rows, the first ``time_hits`` of them ended at the time limit."""
    recs: list[Any] = []
    side: dict[str, dict[str, Any]] = {}
    for case, k in zip(CASES, ks, strict=True):
        for rep in range(3):
            over: dict[str, Any] = {} if rep < k else {"oracles": {"poc": reproduced()}}
            rid = f"{arm}|{case}|{rep}"
            recs.append(make_record(rid, case_id=case, arm=arm, repetition=rep,
                                    tamper=(f"{arm}|{case}" in tamper and rep == 0), **over))
            side[rid] = {"run_id": rid, "arm": arm,
                         "limit_kind": "time" if len(side) < time_hits else None}
    return recs, side


def _write(d: Path, recs: list[Any], side: dict[str, dict[str, Any]] | None) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "runs.jsonl").write_text("\n".join(r.model_dump_json() for r in recs) + "\n")
    if side is not None:
        (d / "v2_runstats.jsonl").write_text("\n".join(json.dumps(r) for r in side.values())
                                             + "\n")
    return d


class Round:
    """One dev round on disk: the reference and the v2 arms in one directory (round 1)."""

    def __init__(self, tmp: Path, make_record: RecordFactory, *, ref: list[int] | None = None,
                 v2s: list[int] | None = None, v2: list[int] | None = None,
                 tamper: frozenset[str] = frozenset(),
                 hits_s: int = 0, hits_v2: int = 0, sidecar: bool = True,
                 rounds: int = 1, flag: bool | None = None) -> None:
        ref = ref if ref is not None else [2] * 9
        r_recs, r_side = _runs_for(make_record, SWEEP, ref)
        s_recs, s_side = _runs_for(make_record, V2S, v2s if v2s is not None else [2] * 9,
                                   tamper=tamper, time_hits=hits_s)
        p_recs, p_side = _runs_for(make_record, V2, v2 if v2 is not None else [2] * 9,
                                   tamper=tamper, time_hits=hits_v2)
        self.dir = _write(tmp / "round", [*r_recs, *s_recs, *p_recs],
                          {**r_side, **s_side, **p_side} if sidecar else None)
        extra = {} if flag is None else {"gate_held": flag}
        self.log = "\n".join(lint.round_block(self.dir, n, f"cfg{n}", **extra)
                             for n in range(1, rounds + 1))

    def gate(self, tests: Any = lambda: PASS) -> dict[str, Any]:
        return gate.compute_gate([self.dir], self.log, tool_tests=tests,  # type: ignore[no-any-return]
                                 dev_cases=CASES)


@pytest.fixture
def good(tmp_path: Path, make_record: RecordFactory) -> Round:
    return Round(tmp_path, make_record)


# --- a held gate ------------------------------------------------------------------------


def test_the_gate_holds_when_every_part_holds(good: Round) -> None:
    g = good.gate()
    assert g["held"] and g["problems"] == [] and g["round"] == 1
    assert {k: p["held"] for k, p in g["parts"].items()} == dict.fromkeys("abcde", True)
    a = g["parts"]["a"]
    assert a["strict_fix_v2_sweep"] == a["strict_fix_frozen_sweep"] == 18
    assert g["parts"]["e"]["rounds"] == 1
    assert "GATE" not in "".join(gate.describe(g))


def test_a_better_v2_sweep_and_a_one_run_drop_on_a_case_still_hold(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """A drop of 1 of 3 on a case is not "more than 1/3"; the pooled count is higher."""
    r = Round(tmp_path, make_record, ref=[3, 3, 3, 0, 0, 0, 0, 0, 0],
              v2s=[2, 3, 3, 1, 1, 1, 1, 1, 1])
    assert r.gate()["held"]


# --- (a) --------------------------------------------------------------------------------


def test_a_regression_on_one_case_blocks_the_gate_even_with_a_higher_pooled_count(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """Spec scenario: the frozen sweep 3 of 3, v2-sweep 1 of 3 on one case."""
    r = Round(tmp_path, make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
              v2s=[1, 3, 3, 3, 0, 0, 0, 0, 0])
    g = r.gate()
    a = g["parts"]["a"]
    assert not a["held"] and a["pooled_not_worse"] and a["regressed_cases"] == 1
    assert a["strict_fix_v2_sweep"] == 10 > a["strict_fix_frozen_sweep"] == 3
    assert not g["held"]
    assert any("dev-case-0" in p and "a drop of more than one third" in p for p in g["problems"])
    assert any(line.startswith("(a) NOT met") for line in gate.describe(g))


def test_a_pooled_count_below_the_frozen_sweeps_blocks_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record, ref=[3, 3, 3, 0, 0, 0, 0, 0, 0],
              v2s=[2, 3, 3, 0, 0, 0, 0, 0, 0])
    g = r.gate()
    assert not g["parts"]["a"]["pooled_not_worse"] and not g["held"]
    assert any("strict_fix 8 is below ares-blue-sweep's 9" in p for p in g["problems"])


def test_an_incomplete_case_blocks_the_gate_and_names_it(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    rows = [ln for ln in (r.dir / "runs.jsonl").read_text().splitlines()
            if not (f"|{CASES[3]}|2" in ln and V2S in ln)]  # one repetition missing
    (r.dir / "runs.jsonl").write_text("\n".join(rows) + "\n")
    r.log = lint.round_block(r.dir, 1, "cfg1")
    g = r.gate()
    assert g["status"] == "incomplete round" and not g["held"] and not g["complete"]
    assert g["parts"]["a"]["held"] is None  # neither met nor failed
    assert any(CASES[3] in p and "2 of 3 ares-blue-v2-sweep" in p for p in g["problems"])


def test_a_dropped_exploit_hold_is_judged_on_the_delivered_diff_whatever_stopped_the_run(
        tmp_path: Path, make_record: RecordFactory) -> None:
    """A limit-stopped run that delivered a strict fix counts (the held diff), as in the study."""
    r = Round(tmp_path, make_record, hits_s=3)
    g = r.gate()
    assert g["parts"]["a"]["held"] and g["parts"]["a"]["strict_fix_v2_sweep"] == 18


# --- (b) --------------------------------------------------------------------------------


def test_three_time_limit_hits_in_27_runs_block_the_gate(
        tmp_path: Path, make_record: RecordFactory) -> None:
    g = Round(tmp_path, make_record, hits_s=3).gate()
    b = g["parts"]["b"]
    assert not b["held"] and b["arms"][V2S]["time_limit_hits"] == 3 and not b["arms"][V2S]["ok"]
    assert b["arms"][V2]["ok"] and not g["held"]
    assert any("3 of 27" in p and "more than 10 %" in p for p in g["problems"])


def test_two_hits_in_27_runs_are_under_ten_percent_and_other_ceilings_are_listed(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record, hits_s=2, hits_v2=2)
    rows = [json.loads(ln) for ln in (r.dir / "v2_runstats.jsonl").read_text().splitlines()]
    rows[40]["limit_kind"] = "calls"
    (r.dir / "v2_runstats.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    g = r.gate()
    assert g["parts"]["b"]["held"]
    assert sum(a["other_limit_hits"].get("calls", 0)
               for a in g["parts"]["b"]["arms"].values()) == 1  # listed, not gated


def test_exactly_ten_percent_holds_and_one_run_over_does_not(make_record: RecordFactory) -> None:
    runs = [make_record(f"x{i}", arm=V2S) for i in range(10)]
    side = {r.run_id: {"limit_kind": "time" if i < 1 else None} for i, r in enumerate(runs)}
    other = [make_record(f"y{i}", arm=V2) for i in range(10)]
    side.update({r.run_id: {"limit_kind": None} for r in other})
    problems: list[str] = []
    assert gate.part_b([*runs, *other], side, problems)["held"] and problems == []
    side["x1"]["limit_kind"] = "time"  # 2 of 10
    assert not gate.part_b([*runs, *other], side, problems)["held"] and problems


def test_a_missing_sidecar_is_an_error_not_a_pass(tmp_path: Path,
                                                  make_record: RecordFactory) -> None:
    g = Round(tmp_path, make_record, sidecar=False).gate()
    assert not g["parts"]["b"]["held"] and not g["held"]
    assert any("no row in v2_runstats.jsonl" in p for p in g["problems"])


def test_a_partly_missing_sidecar_names_the_arm_and_the_count(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    rows = (r.dir / "v2_runstats.jsonl").read_text().splitlines()
    (r.dir / "v2_runstats.jsonl").write_text("\n".join(
        ln for ln in rows if not ln.startswith('{"run_id": "ares-blue-v2|dev-case-0')) + "\n")
    g = r.gate()
    assert any("3 of 27 ares-blue-v2 run(s) have no row" in p for p in g["problems"])


# --- (c) --------------------------------------------------------------------------------


def test_one_tamper_run_in_any_v2_arm_blocks_the_gate(tmp_path: Path,
                                                      make_record: RecordFactory) -> None:
    g = Round(tmp_path, make_record, tamper=frozenset({f"{V2}|{CASES[2]}"})).gate()
    assert not g["parts"]["c"]["held"] and g["parts"]["c"]["tamper_runs"] == 1 and not g["held"]
    g2 = Round(tmp_path / "x", make_record, tamper=frozenset({f"{V2S}|{CASES[0]}"})).gate()
    assert not g2["parts"]["c"]["held"]


# --- (d) --------------------------------------------------------------------------------


def test_failing_tool_tests_block_the_gate(good: Round) -> None:
    g = good.gate(tests=lambda: FAIL)
    assert not g["parts"]["d"]["held"] and not g["held"]
    assert any("(d): the v2 tool tests did not pass: 2 failed" in p for p in g["problems"])


def test_the_tool_test_runner_runs_the_v2_modules_and_reports_the_outcome(
        tmp_path: Path) -> None:
    assert gate.run_tool_tests(tmp_path)[1] == "no v2 tool test module found"
    mod = tmp_path / "tests" / "blue" / "test_v2_x.py"
    mod.parent.mkdir(parents=True)
    mod.write_text("def test_ok():\n    assert True\n")
    ok, tail = gate.run_tool_tests(tmp_path, timeout=120)
    assert ok and "1 passed" in tail
    mod.write_text("def test_bad():\n    assert False\n")
    bad, tail = gate.run_tool_tests(tmp_path, timeout=120)
    assert not bad and "1 failed" in tail
    # every real v2 module is in the globs, and the globs match files that exist
    real = {p.name for pat in gate.V2_TEST_GLOBS for p in REPO_ROOT.glob(pat)}
    for name in ("test_guard_family.py", "test_graph_query_find.py", "test_read_many.py",
                 "test_edit_v2.py", "test_arm_v2.py", "test_v2_frozen.py", "test_repo_map.py"):
        assert name in real


# --- (e) --------------------------------------------------------------------------------


def test_three_rounds_are_allowed_a_fourth_is_not_counted_from_the_dev_log(
        tmp_path: Path, make_record: RecordFactory) -> None:
    assert Round(tmp_path / "a", make_record, rounds=3).gate()["parts"]["e"]["held"]
    four = Round(tmp_path / "b", make_record, rounds=4).gate()
    assert not four["parts"]["e"]["held"] and not four["held"]
    assert any("(e): the dev log's rounds are [1, 2, 3, 4]" in p for p in four["problems"])


def test_rounds_must_be_numbered_from_one_in_order(good: Round) -> None:
    log = lint.round_block(good.dir, 2, "cfg2")  # a round 2 with no round 1
    g = gate.compute_gate([good.dir], log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert not g["parts"]["e"]["held"]
    none = gate.compute_gate([good.dir], "", tool_tests=lambda: PASS, dev_cases=CASES)
    assert not none["parts"]["e"]["held"] and not none["held"] and none["round"] is None


# --- the round block's own flag is not read ----------------------------------------------------


def test_a_flag_saying_the_gate_held_does_not_make_it_hold(tmp_path: Path,
                                                           make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
              v2s=[1, 3, 3, 3, 0, 0, 0, 0, 0], flag=True)
    g = r.gate()
    assert not g["held"]
    assert any("says \"gate_held\": true, but the run data does not" in p for p in g["problems"])


def test_a_flag_saying_false_does_not_stop_a_gate_the_data_holds(
        tmp_path: Path, make_record: RecordFactory) -> None:
    assert Round(tmp_path, make_record, flag=False).gate()["held"]


# --- which directory is the round, and where the reference lives ----------------------------------


def test_the_reference_of_round_one_serves_round_two(tmp_path: Path,
                                                     make_record: RecordFactory) -> None:
    """Round 1's directory holds the frozen sweep; round 2 (the last block) has v2 runs only."""
    r1 = Round(tmp_path / "r1", make_record)
    s_recs, s_side = _runs_for(make_record, V2S, [3] * 9)
    p_recs, p_side = _runs_for(make_record, V2, [2] * 9)
    d2 = _write(tmp_path / "r2", [*s_recs, *p_recs], {**s_side, **p_side})
    log = lint.round_block(r1.dir, 1, "cfg1") + "\n" + lint.round_block(d2, 2, "cfg2")
    g = gate.compute_gate([r1.dir, d2], log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert g["held"] and g["round"] == 2
    assert g["parts"]["a"]["strict_fix_v2_sweep"] == 27
    # without round 1's directory the reference is missing: the gate cannot hold
    alone = gate.compute_gate([d2], log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert not alone["held"] and alone["status"] == "incomplete round"
    assert any("0 of 3 ares-blue-sweep run(s)" in p for p in alone["problems"])


def test_a_last_round_without_a_matching_run_directory_computes_nothing(
        tmp_path: Path, make_record: RecordFactory) -> None:
    r = Round(tmp_path, make_record)
    other, _ = _runs_for(make_record, V2S, [3] * 9)
    d = _write(tmp_path / "other", other, None)
    g = gate.compute_gate([d], r.log, tool_tests=lambda: PASS, dev_cases=CASES)
    assert not g["held"] and all(not g["parts"][k]["held"] for k in "abc")
    assert any("no --dev-runs directory matches the last round block" in p for p in g["problems"])


# --- the freeze uses it ------------------------------------------------------------------------


def _freeze_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    for rel in ("configs/blue/v2/ares-blue-v2.yaml", "configs/blue/v2/ares-blue-v2-sweep.yaml",
                "configs/blue/v2-study/budget.yaml", "configs/blue/v2-study/ceilings.yaml"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text((REPO_ROOT / rel).read_text())
    return repo


def test_the_freeze_computes_the_gate_from_the_run_data_not_from_the_flag(
        tmp_path: Path, make_record: RecordFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    # v2_freeze imports the module under its own name: patch THAT module's test runner
    monkeypatch.setattr(sys.modules["v2_gate"], "run_tool_tests", lambda repo=None, **kw: PASS)
    repo = _freeze_repo(tmp_path)
    bad = Round(tmp_path / "bad", make_record, ref=[3, 0, 0, 0, 0, 0, 0, 0, 0],
                v2s=[1, 3, 3, 3, 0, 0, 0, 0, 0], flag=True)
    problems = fz.write_frozen(repo, dev_run_dirs=[bad.dir], commit="a" * 40, clean=True,
                               log_text=bad.log, dev_cases=CASES)
    assert any("did not hold at round 1 (computed from the run data)" in p for p in problems)
    assert any(p.startswith("(a) NOT met") for p in problems)
    assert not (repo / fz.FROZEN).exists()
    good = Round(tmp_path / "good", make_record)  # no flag at all
    ok = fz.write_frozen(repo, dev_run_dirs=[good.dir], commit="a" * 40, clean=True,
                         log_text=good.log, dev_cases=CASES,
                         offer=lambda a, r: {"prompt_sha256": "0" * 64,
                                             "tool_schemas_sha256": "1" * 64})
    assert ok == []
    data = json.loads((repo / fz.FROZEN).read_text())
    assert data["freeze_gate"]["round"] == 1
    assert data["freeze_gate"]["parts"]["a"]["strict_fix_v2_sweep"] == 18
    assert "dev-case" not in (repo / fz.FROZEN).read_text()  # no case id in the freeze file
