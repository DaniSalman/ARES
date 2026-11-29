"""The parametrised pre-registered analysis (task 6.1): ``labs/blue/tools/real_analysis.py`` run
for the REAL-JR spec (it must reproduce the published 3/27 vs 7/27, p = 0.2845) and for the v2
spec (held-diff success, the labelled limit-stop views, Holm over three, the minimum case count,
the log-completeness check). Synthetic records only; no model."""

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

TOOL = REPO_ROOT / "labs" / "blue" / "tools" / "real_analysis.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("real_analysis_under_test", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["real_analysis_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


ra = _load()

# The nine REAL-JR cases, in the order of the published per-case table (public, then private).
JR_CASES = ["htb-cap-jr", "htb-doubletake-jr", "htb-makesense-jr", "htb-odori-jr",
            "htb-twomillion-jr", "priv-case1", "priv-case2", "priv-case3", "priv-case4"]
# k out of 3 under the primary view, reconstructed from the published aggregates: public cases
# (REAL_PROGRESS.md), private cases fixed by the pooled totals 7 vs 3, 6 of 9 strata informative,
# a sign test of 2 up / 3 down and a mean per-case difference of -0.148.
JR_BASE = [0, 0, 0, 1, 0, 1, 0, 2, 3]
JR_SWEEP = [0, 0, 0, 0, 1, 1, 1, 0, 0]
JR_BLUE = [0, 0, 0, 0, 1, 1, 1, 1, 3]  # 7 of 27, as published


def rec(make_record: RecordFactory, arm: str, case: str, rep: int, ok: bool,
        stopped: bool = False) -> Any:
    over = {} if ok else {"oracles": {"poc": reproduced()}}
    return make_record(f"{arm}|{case}|{rep}", case_id=case, arm=arm, repetition=rep,
                       result={"budget_exhausted": stopped}, **over)


def build(make_record: RecordFactory, table: dict[str, list[int]], cases: list[str],
          reps: int = 3) -> list[Any]:
    out = []
    for arm, ks in table.items():
        for case, k in zip(cases, ks, strict=True):
            out += [rec(make_record, arm, case, r, r < k) for r in range(reps)]
    return out


# --- REAL-JR is reproduced exactly ----------------------------------------------------


def test_the_real_jr_analysis_reproduces_3_of_27_vs_7_of_27_and_p_0_2845(
        make_record: RecordFactory) -> None:
    recs = build(make_record, {ra.BASE: JR_BASE, ra.BLUE: JR_BLUE, ra.SWEEP: JR_SWEEP}, JR_CASES)
    rep = ra.analyse(recs, ra.REAL_JR)
    c = rep["views"]["primary"]["contrasts"][f"{ra.SWEEP} vs {ra.BASE}"]
    assert (c["k_a"], c["n_a"], c["k_b"], c["n_b"]) == (3, 27, 7, 27)
    assert round(float(c["p"]), 4) == 0.2845 and c["informative"] == 6 and c["strata"] == 9
    up, down, ties, p_sign = c["sign"]
    assert (up, down, ties) == (2, 3, 4) and p_sign == 1.0
    est, lo, hi = c["ci"]
    assert round(est, 3) == -0.148 and lo < est < hi
    assert rep["n_cases"] == 9 and not rep["descriptive"] and not rep["incomplete"]
    sec = rep["views"]["primary"]
    assert set(sec["holm"]) == {f"{ra.BLUE} vs {ra.BASE}", f"{ra.SWEEP} vs {ra.BLUE}"}
    # the REAL-JR rule is kept: a budget stop is a failure under its primary view
    assert ra.REAL_JR.views[0] == "primary"
    assert rep["decision"]["claim"] is False  # the published null


def test_the_original_cli_output_is_unchanged(tmp_path: Path, make_record: RecordFactory,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    recs = build(make_record, {ra.BASE: JR_BASE, ra.BLUE: JR_BLUE, ra.SWEEP: JR_SWEEP}, JR_CASES)
    (tmp_path / "runs.jsonl").write_text(
        "\n".join(r.model_dump_json() for r in recs) + "\n", encoding="utf-8")
    assert ra.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "PRIMARY  sweep vs baseline: 3/27 vs 7/27  informative strata 6/9" in out
    assert "stratified exact two-sided p = 0.2845" in out
    assert "Holm over the two secondary contrasts" in out


def test_the_real_jr_success_definition_counts_a_budget_stop_as_a_failure(
        make_record: RecordFactory) -> None:
    recs = [rec(make_record, ra.BASE, "htb-x-jr", r, True, stopped=(r == 0)) for r in range(3)]
    recs += [rec(make_record, ra.SWEEP, "htb-x-jr", r, True) for r in range(3)]
    recs += [rec(make_record, ra.BLUE, "htb-x-jr", r, True) for r in range(3)]
    rep = ra.analyse(recs, ra.REAL_JR)
    c = rep["views"]["primary"]["contrasts"][f"{ra.SWEEP} vs {ra.BASE}"]
    assert (c["k_a"], c["k_b"]) == (3, 2)  # the stopped baseline run is not a success
    assert rep["views"]["as-scored"]["contrasts"][f"{ra.SWEEP} vs {ra.BASE}"]["k_b"] == 3


# --- the v2 study ---------------------------------------------------------------------

V2_ARMS = ra.V2.arms
V2_CASES = [f"htb-fresh-{i:02d}" if i < 6 else f"pc-fresh{i:04d}" for i in range(12)]


def v2_table(n: int = 12, **ks: list[int]) -> dict[str, list[int]]:
    table = {arm: [0] * n for arm in V2_ARMS}
    for name, k in ks.items():
        table[name.replace("_", "-")] = k
    return table


def side_for(recs: list[Any]) -> dict[str, dict[str, Any]]:
    """A run-stats sidecar row per run (the v2 study refuses to analyse without one)."""
    return {r.run_id: {"run_id": r.run_id, "arm": r.arm,
                       "limit_kind": "budget" if r.result.budget_exhausted else None}
            for r in recs}


def v2_analyse(recs: list[Any], **kw: Any) -> dict[str, Any]:
    return ra.analyse(recs, ra.V2, sidecar=side_for(recs), **kw)  # type: ignore[no-any-return]


def test_a_claim_needs_a_rejecting_primary_test_and_the_direction_for_v2_sweep(
        make_record: RecordFactory) -> None:
    better = v2_table(ares_blue_v2_sweep=[3] * 8 + [0] * 4)
    rep = v2_analyse(build(make_record, better, V2_CASES))
    assert rep["n_cases"] == 12 and not rep["descriptive"]
    d = rep["decision"]
    assert d["claim"] is True and d["p"] < 0.05 and d["direction_favours_primary_arm"]
    assert "direction favours ares-blue-v2-sweep" in d["reason"]
    worse = v2_table(baseline_harness=[3] * 8 + [0] * 4)  # significant, but the wrong way
    rep2 = v2_analyse(build(make_record, worse, V2_CASES))
    d2 = rep2["decision"]
    assert d2["p"] < 0.05 and d2["claim"] is False and not d2["direction_favours_primary_arm"]
    assert "direction favours baseline-harness: no claim" in d2["reason"]
    null = v2_analyse(build(make_record, v2_table(), V2_CASES))
    assert null["decision"]["claim"] is False and "does not reject" in null["decision"]["reason"]


def test_holm_runs_over_the_three_secondary_contrasts_only(make_record: RecordFactory) -> None:
    table = v2_table(ares_blue_v2_sweep=[3] * 6 + [0] * 6, ares_blue_v2=[2, 3, 3, 0, 0, 0] * 2)
    rep = v2_analyse(build(make_record, table, V2_CASES))
    block = rep["views"]["held-diff"]
    sec = {f"{a} vs {b}" for a, b in ra.V2.secondary}
    assert sec == {"ares-blue-v2-sweep vs ares-blue-sweep", "ares-blue-v2 vs baseline-harness",
                   "ares-blue-v2 vs ares-blue"}
    assert set(block["holm"]) == sec and len(block["holm"]) == 3
    raw = {k: float(block["contrasts"][k]["p"]) for k in sec}
    for k in sec:
        assert block["holm"][k] >= raw[k] - 1e-12  # adjusted is never smaller
    smallest = min(raw, key=raw.__getitem__)
    assert block["holm"][smallest] == pytest.approx(min(1.0, 3 * raw[smallest]))
    # the two descriptive contrasts are computed, but carry no Holm entry
    for a, b in ra.V2.descriptive:
        assert f"{a} vs {b}" in block["contrasts"] and f"{a} vs {b}" not in block["holm"]


def test_fewer_than_twelve_complete_cases_is_descriptive_and_never_a_claim(
        make_record: RecordFactory) -> None:
    table = v2_table(8, ares_blue_v2_sweep=[3] * 8)
    rep = v2_analyse(build(make_record, table, V2_CASES[:8]))
    assert rep["descriptive"] and rep["decision"]["p"] < 0.05
    assert rep["decision"]["claim"] is False and "descriptive study" in rep["decision"]["reason"]
    assert "DESCRIPTIVE: fewer than 12 complete cases" in ra.render(rep, ra.V2)


def test_a_missing_cell_refuses_to_report(tmp_path: Path, make_record: RecordFactory,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    recs = build(make_record, v2_table(), V2_CASES)
    dropped = next(r for r in recs if r.arm == "ares-blue-sweep" and r.case_id == V2_CASES[3]
                   and r.repetition == 1)
    recs.remove(dropped)
    with pytest.raises(ra.IncompleteLogError, match="missing cell"):
        v2_analyse(recs)
    (tmp_path / "runs.jsonl").write_text(
        "\n".join(r.model_dump_json() for r in recs) + "\n", encoding="utf-8")
    (tmp_path / "v2_runstats.jsonl").write_text(
        "\n".join(json.dumps(row) for row in side_for(recs).values()) + "\n", encoding="utf-8")
    assert ra.main_v2([str(tmp_path)]) == 2
    assert "REFUSED" in capsys.readouterr().out


def test_incomplete_strata_are_excluded_and_listed_and_planned_cases_too(
        make_record: RecordFactory) -> None:
    recs = build(make_record, v2_table(11), V2_CASES[:11])
    two = {arm: [0] for arm in V2_ARMS}
    recs += build(make_record, two, [V2_CASES[11]], reps=2)  # a spend stop: 2 of 3 in all arms
    rep = v2_analyse(recs, planned=[*V2_CASES, "htb-never-ran"])
    assert rep["n_cases"] == 11 and rep["descriptive"]
    assert rep["incomplete"][V2_CASES[11]] == "2 of 3 repetitions in every arm"
    assert rep["incomplete"]["htb-never-ran"] == "no runs in the log"
    assert "INCOMPLETE (excluded)" in ra.render(rep, ra.V2)


def test_the_design_effect_contrast_and_the_views_are_printed(make_record: RecordFactory) -> None:
    table = v2_table(ares_blue_v2_sweep=[3] * 6 + [1] * 6, ares_blue_sweep=[1] * 12)
    text = ra.render(v2_analyse(build(make_record, table, V2_CASES)), ra.V2)
    assert "PRIMARY  ares-blue-v2-sweep vs baseline-harness:" in text
    assert "ares-blue-v2-sweep vs ares-blue-sweep:" in text
    assert "(the design effect at an identical budget)" in text
    assert "PRIMARY: strict_fix of the delivered (held) diff" in text
    assert "labelled view: a run ended by a limit is a failure (the REAL-JR rule)" in text
    assert "labelled view: runs ended by a limit are dropped" in text
    assert "descriptive ares-blue-sweep vs baseline-harness:" in text
    assert "CLAIM DECISION:" in text


def test_the_primary_scores_the_held_diff_and_the_labelled_views_differ(
        make_record: RecordFactory) -> None:
    arm, case = "ares-blue-v2-sweep", "pc-fresh0000"
    runs = [rec(make_record, arm, case, 0, True), rec(make_record, arm, case, 1, True),
            rec(make_record, arm, case, 2, False)]
    side = {runs[1].run_id: {"limit_kind": "time"}, runs[0].run_id: {"limit_kind": None},
            runs[2].run_id: {"limit_kind": "tokens"}}
    judge = ra.v2_outcome_for(side)
    assert [judge(r, "held-diff") for r in runs] == [True, True, False]  # a limit stop counts
    assert [judge(r, "limit-stop-as-failure") for r in runs] == [True, False, False]
    assert [judge(r, "excl-limit-stops") for r in runs] == [True, None, None]
    with pytest.raises(ValueError):
        judge(runs[0], "other")
    # without a sidecar the arm's own budget flag is the only signal (as in REAL-JR)
    flagged = rec(make_record, arm, case, 3, True, stopped=True)
    assert ra.limit_kind_of(flagged, None) == "budget" and ra.limit_kind_of(runs[0], None) is None
    assert ra.limit_kind_of(runs[1], side) == "time"


def test_limit_shares_and_disagreements_are_reported_per_arm(
        make_record: RecordFactory) -> None:
    recs = build(make_record, v2_table(), V2_CASES)
    side = {r.run_id: {"arm": r.arm,
                       "limit_kind": "time" if (r.arm == "baseline-harness"
                                                and r.repetition == 0) else None,
                       "disagreement": "arm flagged a budget stop, usage is within every limit"
                       if r.run_id.endswith("|htb-fresh-00|1") and r.arm == "ares-blue"
                       else ""} for r in recs}
    rep = ra.analyse(recs, ra.V2, sidecar=side)
    s = rep["limit_shares"]["baseline-harness"]
    assert s["runs"] == 36 and s["by_kind"] == {"time": 12} and round(s["share"], 3) == 0.333
    assert rep["limit_shares"]["ares-blue"]["by_kind"] == {}
    assert len(rep["disagreements"]) == 1 and "ares-blue" in rep["disagreements"][0][1]
    text = ra.render(rep, ra.V2)
    assert "baseline-harness: 12/36 (33%) {'time': 12}" in text
    assert "arm flag vs derived limit: disagreements" in text


def test_the_v2_spec_is_the_preregistered_one() -> None:
    v = ra.V2
    assert v.primary == ("ares-blue-v2-sweep", "baseline-harness")
    assert len(v.secondary) == 3 and len(v.descriptive) == 2
    assert (v.reps, v.min_cases, v.alpha) == (3, 12, 0.05)
    assert v.views == ("held-diff", "limit-stop-as-failure", "excl-limit-stops")
    assert set(v.arms) == {"baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2",
                           "ares-blue-v2-sweep"}


def test_arms_outside_the_spec_are_ignored(make_record: RecordFactory) -> None:
    recs = build(make_record, v2_table(), V2_CASES)
    recs += [rec(make_record, "ares-blue-sample", V2_CASES[0], r, True) for r in range(3)]
    assert v2_analyse(recs)["n_cases"] == 12


# --- the v2 study never falls back to the arm's own budget flag --------------------------------


def test_a_missing_sidecar_is_an_error_not_a_silent_fallback(
        tmp_path: Path, make_record: RecordFactory, capsys: pytest.CaptureFixture[str]) -> None:
    recs = build(make_record, v2_table(), V2_CASES)
    with pytest.raises(ra.MissingSidecarError, match="no v2_runstats.jsonl was found"):
        ra.analyse(recs, ra.V2)
    with pytest.raises(ra.MissingSidecarError, match="no v2_runstats.jsonl was found"):
        ra.analyse(recs, ra.V2, sidecar={})
    (tmp_path / "runs.jsonl").write_text(
        "\n".join(r.model_dump_json() for r in recs) + "\n", encoding="utf-8")
    assert ra.main_v2([str(tmp_path)]) == 2  # no sidecar file next to the runs
    out = capsys.readouterr().out
    assert "REFUSED" in out and "does not fall back to the arm's own budget flag" in out
    assert "--runstats" in out


def test_a_sidecar_that_misses_some_runs_names_how_many(make_record: RecordFactory) -> None:
    recs = build(make_record, v2_table(), V2_CASES)
    side = side_for(recs)
    for r in recs[:5]:
        del side[r.run_id]
    with pytest.raises(ra.MissingSidecarError, match=r"5 of 180 run\(s\) have no row"):
        ra.analyse(recs, ra.V2, sidecar=side)
    side.update(side_for(recs[:5]))
    assert ra.analyse(recs, ra.V2, sidecar=side)["n_cases"] == 12  # complete: analysed


def test_the_judge_and_the_limit_shares_do_not_fall_back_either(
        make_record: RecordFactory) -> None:
    r = rec(make_record, "ares-blue-v2", V2_CASES[0], 0, True, stopped=True)
    with pytest.raises(ra.MissingSidecarError, match="no v2_runstats.jsonl row for run"):
        ra.v2_outcome_for(None)(r, "held-diff")
    with pytest.raises(ra.MissingSidecarError):
        ra.limit_kind_of(r, {}, required=True)
    assert ra.limit_kind_of(r, {}) == "budget"  # the REAL-JR default is unchanged


def test_real_jr_needs_no_sidecar(make_record: RecordFactory) -> None:
    recs = build(make_record, {"baseline-harness": JR_BASE, "ares-blue": JR_BLUE,
                               "ares-blue-sweep": JR_SWEEP}, JR_CASES)
    assert ra.analyse(recs, ra.REAL_JR)["n_cases"] == 9 and not ra.REAL_JR.requires_sidecar
    assert ra.V2.requires_sidecar
