"""Pre-registration and selection guards (M3-fix N4, N6, N7, N8; justification)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import RecordFactory, reproduced

from ares.eval.blue.protocol import Budget, write_jsonl
from ares.eval.blue.run import (
    DEV_SCREEN_BUDGET_FILE,
    EvalAbortedError,
    RunConfig,
    confirmatory_budget_hash,
    run_eval,
    split_problems,
)
from ares.eval.blue.sandbox import EgressSelfTest
from ares.eval.blue.select import (
    IncompleteScreenError,
    justify,
    planned_dev_cases,
    screen_records,
    select_champion,
)

SCREEN = Budget.model_validate(yaml.safe_load(DEV_SCREEN_BUDGET_FILE.read_text()))
CASES = ("d1", "d2", "d3", "d4")


SINGLE_PHASED = ("ares-blue-single", "ares-blue-phased")  # the planned arms (explicit)

def _screen(make_record: RecordFactory, arm: str, fixed: dict[str, int],
            **over: Any) -> list[Any]:
    out = []
    for case in CASES:
        for rep in range(3):
            fields: dict[str, Any] = {
                "case_id": case, "arm": arm, "repetition": rep, "temperature": 0.7,
                "model_name": "m", "config": f"{arm}/raw@00000001", "budget": SCREEN,
                "cost_usd": 0.01, **over}
            if rep >= fixed.get(case, 0):
                fields["oracles"] = {"poc": reproduced()}
            out.append(make_record(f"{arm}:{case}:{rep}:{fields.get('exposure', 'b')}",
                                   **fields))
    return out


def test_screen_runs_are_exploit_blind_only(make_record: RecordFactory) -> None:
    """N6: an exposure=full run is not a screen run."""
    blind = _screen(make_record, "ares-blue-single", {"d1": 3})
    full = _screen(make_record, "ares-blue-single", {}, exposure="full")
    assert screen_records(blind + full) == blind


def test_the_screen_must_run_at_the_shared_temperature(make_record: RecordFactory) -> None:
    """N6: one temperature across the screen is not enough; it must be 0.7."""
    a = _screen(make_record, "ares-blue-single", {"d1": 3}, temperature=0.2)
    b = _screen(make_record, "ares-blue-phased", {"d1": 3}, temperature=0.2)
    with pytest.raises(IncompleteScreenError, match="pre-registered shared 0.7"):
        select_champion(a + b, CASES, planned_arms=SINGLE_PHASED, n_resamples=100)


def test_arms_outside_the_planned_set_are_excluded_and_named(
        make_record: RecordFactory) -> None:
    a = _screen(make_record, "ares-blue-single", {"d1": 3})
    b = _screen(make_record, "ares-blue-phased", {"d1": 3, "d2": 3})
    base = _screen(make_record, "baseline-harness", {"d1": 3, "d2": 3, "d3": 3},
                   config="baseline-harness/raw@1")
    sel = select_champion(a + b + base, CASES, planned_arms=SINGLE_PHASED, n_resamples=100)
    assert sel.excluded == ("baseline-harness: 12 run(s) not in the screen's planned arm set",)
    assert {s.key[0] for s in sel.scores} == {"ares-blue-single", "ares-blue-phased"}


def test_justification_records_the_call_hashes_commit_and_planned_cases(
        make_record: RecordFactory, tmp_path: Path) -> None:
    import hashlib

    a_dir, b_dir = tmp_path / "single", tmp_path / "phased"
    a_dir.mkdir()
    b_dir.mkdir()
    write_jsonl(_screen(make_record, "ares-blue-single", {"d1": 3}), a_dir / "runs.jsonl")
    write_jsonl(_screen(make_record, "ares-blue-phased", {"d1": 3}), b_dir / "runs.jsonl")
    (a_dir / "excluded.json").write_text(json.dumps({"d5": ["reference fix fails F2"]}))
    manifest = tmp_path / "manifest.yaml"
    manifest.write_text("cases: []\n")

    class _C:
        def __init__(self, cid: str, split: str) -> None:
            self.id, self.split = cid, split

    import ares.eval.blue.cases as cases_mod

    fake = type("M", (), {"cases": tuple(_C(c, "dev") for c in (*CASES, "d5"))
                          + (_C("t1", "test"),)})()
    mp = pytest.MonkeyPatch()
    mp.setattr(cases_mod, "load_manifest", lambda _p: fake)
    try:
        assert planned_dev_cases(manifest, [a_dir / "runs.jsonl"]) == list(CASES)
        out = justify([a_dir / "runs.jsonl", b_dir / "runs.jsonl"], manifest,
                      planned_arms=["ares-blue-single", "ares-blue-phased"],
                      n_resamples=100)
    finally:
        mp.undo()
    assert out["call"].startswith("select_champion(records, planned_cases=['d1', 'd2', "
                                  "'d3', 'd4'], planned_arms=")
    assert out["inputs"][0]["sha256"] == hashlib.sha256(
        (a_dir / "runs.jsonl").read_bytes()).hexdigest()
    assert out["inputs"][1]["n_records"] == 12 and out["commit"] == "c0ffee"
    assert out["champion"]["arm"] == "ares-blue-single"  # tie: the simpler arm


def test_selection_refuses_mixed_commits(make_record: RecordFactory) -> None:
    a = _screen(make_record, "ares-blue-single", {"d1": 3})
    b = _screen(make_record, "ares-blue-phased", {"d1": 3}, commit="other")
    with pytest.raises(IncompleteScreenError, match="code commits"):
        select_champion(a + b, CASES, planned_arms=SINGLE_PHASED, n_resamples=100)


# --------------------------------------------------------------------------- #
# N7 / N8: the test split
# --------------------------------------------------------------------------- #


def _cfg(**kw: Any) -> RunConfig:
    return RunConfig(**{"arms": ("ares-blue-stub",), "budget": SCREEN, "commit": "c",
                        "repetitions": 1, **kw})


def test_test_split_needs_the_freeze_tag_and_the_confirmatory_budget(make_case: Any) -> None:
    case = make_case("t1", split="test")
    screen_hash = confirmatory_budget_hash()
    assert split_problems([make_case("d1")], _cfg(), "x", None) == []  # dev: no rule
    assert split_problems([case], _cfg(), screen_hash, lambda _c: True) == []
    no_tag = split_problems([case], _cfg(), screen_hash, None)
    assert len(no_tag) == 1 and "no --freeze-tag" in no_tag[0]
    assert "does not descend" in split_problems([case], _cfg(), screen_hash,
                                                lambda _c: False)[0]
    other = split_problems([case], _cfg(), "deadbeef", lambda _c: True)
    assert "not the pre-registered confirmatory budget" in other[0]


def test_a_named_confirmatory_budget_replaces_the_dev_screens_and_the_guard_still_bites(
        make_case: Any, tmp_path: Path) -> None:
    """The v2 study pre-registers its own budget file (``--confirmatory-budget``): a test-split
    run must then hash equal to THAT file; the dev screen's budget no longer passes."""
    import yaml

    from ares.eval.blue.protocol import Budget, budget_hash

    case = make_case("t1", split="test")
    study = tmp_path / "budget.yaml"
    study.write_text(yaml.safe_dump({"max_tokens": 1_700_000, "max_tool_calls": 300,
                                     "max_wall_s": 1800, "max_retest_calls": 0}), encoding="utf-8")
    study_hash = budget_hash(Budget.model_validate(yaml.safe_load(study.read_text())))
    cfg = _cfg(confirmatory_budget_file=study)
    assert split_problems([case], cfg, study_hash, lambda _c: True) == []
    assert study_hash != confirmatory_budget_hash()
    dev_screen = split_problems([case], cfg, confirmatory_budget_hash(), lambda _c: True)
    assert "not the pre-registered confirmatory budget" in dev_screen[0]
    assert str(study) in dev_screen[0]
    assert "not the pre-registered confirmatory budget" in split_problems(
        [case], cfg, "deadbeef", lambda _c: True)[0]
    # the default is unchanged: the dev screen's budget, and the study's budget does not pass there
    assert split_problems([case], _cfg(), study_hash, lambda _c: True)


def test_the_cli_flag_names_the_confirmatory_budget() -> None:
    from ares.cli import build_parser

    eb = build_parser().parse_args(["eval", "blue", "--confirmatory-budget", "x.yaml"])
    assert eb.confirmatory_budget == "x.yaml"
    assert build_parser().parse_args(["eval", "blue"]).confirmatory_budget is None


def test_run_eval_refuses_a_test_case_before_anything_starts(
        make_case: Any, tmp_path: Path) -> None:
    started: list[str] = []

    def egress() -> EgressSelfTest:
        started.append("egress")
        return EgressSelfTest(True, "ok")

    with pytest.raises(EvalAbortedError, match="freeze-tag"):
        run_eval([make_case("d1"), make_case("t1", split="test")], _cfg(),
                 executor=object(), egress_check=egress,  # type: ignore[arg-type]
                 out_dir=tmp_path / "out")
    assert started == []  # not even the egress check ran


def test_cli_requires_split_and_a_freeze_tag_for_test(
        tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch, make_case: Any) -> None:
    from ares.cli import main

    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest", lambda _p: type(
        "M", (), {"cases": (make_case("d1"), make_case("t1", split="test"))})())
    assert main(["eval", "blue", "--manifest", str(manifest), "--out",
                 str(tmp_path / "o")]) == 2
    assert "--split dev|test is required" in capsys.readouterr().err
    assert main(["eval", "blue", "--split", "test", "--manifest", str(manifest), "--out",
                 str(tmp_path / "o")]) == 2
    assert "need --freeze-tag" in capsys.readouterr().err


def test_the_confirmatory_budget_is_the_dev_screen_budget() -> None:
    from ares.eval.blue.protocol import budget_hash

    assert confirmatory_budget_hash() == budget_hash(Budget(
        max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900, max_retest_calls=0))


# --------------------------------------------------------------------------- #
# Validator M4-3: a planned arm with no runs, --arms, the screen budget
# --------------------------------------------------------------------------- #


def test_a_planned_arm_without_runs_is_refused(make_record: RecordFactory) -> None:
    a = _screen(make_record, "ares-blue-single", {"d1": 3})
    b = _screen(make_record, "ares-blue-phased", {"d1": 3})
    with pytest.raises(IncompleteScreenError, match=r"\['ares-blue-sweep'\] have no runs"):
        select_champion(a + b, CASES, planned_arms=("ares-blue-single", "ares-blue-phased",
                                                    "ares-blue-sweep"), n_resamples=100)
    sel = select_champion(a + b, CASES, planned_arms=SINGLE_PHASED,
                          n_resamples=100)
    assert sel.champion.key[0] == "ares-blue-single"


def test_the_screen_must_run_at_the_pre_registered_budget(make_record: RecordFactory) -> None:
    other = Budget(max_tokens=500_000, max_tool_calls=40, max_wall_s=900, max_retest_calls=0)
    a = _screen(make_record, "ares-blue-single", {"d1": 3}, budget=other)
    b = _screen(make_record, "ares-blue-phased", {"d1": 3}, budget=other)
    with pytest.raises(IncompleteScreenError, match="pre-registered dev-screen budget"):
        select_champion(a + b, CASES, planned_arms=SINGLE_PHASED, n_resamples=100)


def test_justify_cli_takes_the_screened_arms(make_record: RecordFactory, tmp_path: Path,
                                             capsys: pytest.CaptureFixture[str],
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.eval.blue import select as select_mod

    runs = tmp_path / "runs.jsonl"
    write_jsonl(_screen(make_record, "ares-blue-single", {"d1": 3})
                + _screen(make_record, "ares-blue-phased", {"d1": 3}), runs)
    monkeypatch.setattr(select_mod, "planned_dev_cases", lambda _m, _r: list(CASES))
    with pytest.raises(SystemExit):
        select_mod.main([str(runs)])  # --arms is required
    assert select_mod.main([str(runs), "--arms", "ares-blue-single,ares-blue-sweep"]) == 2
    assert "['ares-blue-sweep'] have no runs" in capsys.readouterr().err
    assert select_mod.main([str(runs), "--arms", "ares-blue-single,ares-blue-phased"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "planned_arms=['ares-blue-single', 'ares-blue-phased']" in out["call"]
