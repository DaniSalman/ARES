"""The pre-registered confirmatory analysis (``labs/blue/tools/v2_confirm_analysis.py``):
known-answer statistics (one-sided stratified exact test, one-sided sign test, bootstrap),
the Holm family of 14 with dropped blocks, the dropping rule, errored attempts, merged ``--jobs``
shards (no double counting) and the reported-class versus full ``strict_fix``. Synthetic run
records only; no model."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from collections.abc import Callable
from itertools import product
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from conftest import RecordFactory, blocked, reproduced

from ares.eval.blue.cases import REPO_ROOT

TOOLS = REPO_ROOT / "labs" / "blue" / "tools"


def _load() -> ModuleType:
    sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("v2_confirm_analysis_t",
                                                  TOOLS / "v2_confirm_analysis.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_confirm_analysis_t"] = mod
    spec.loader.exec_module(mod)
    return mod


va = _load()
CASES = [f"case-{i:02d}" for i in range(12)]
MARKER = ('<!-- v2-repetitions-amendment: {"date": "2026-12-01", "repetitions": 1, '
          '"stage2": "cancelled", "decided_before_outcomes_read": true} -->')


@pytest.fixture(autouse=True)
def _pre_amendment_design(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """By default the CLI sees a pre-commit file without the amendment marker (design = 2
    repetitions), whatever the real file says; the amendment tests write their own."""
    f = tmp_path / "PRECOMMIT_NO_MARKER.md"
    f.write_text("# pre-commit without the repetitions amendment\n", encoding="utf-8")
    monkeypatch.setattr(va, "PRECOMMIT", f)
    return f
ARMS = list(va.ARMS)
Success = Callable[[str, str, int], bool]  # (arm, case, rep) -> strict_fix


def rec(make_record: RecordFactory, tier: str, arm: str, case: str, rep: int, ok: bool, **over: Any
        ) -> Any:
    oracles = {} if ok else {"oracles": {"poc": reproduced()}}
    result = over.pop("result", None)
    return make_record(f"{tier}|{arm}|{case}|{rep}", case_id=case, arm=arm, repetition=rep,
                       exposure="blind", temperature=0.7, model_name="deepseek/deepseek-chat",
                       result=result, **oracles, **over)


def block(make_record: RecordFactory, tier: str, success: Success, cases: list[str] | None = None,
          reps: int = 2) -> list[Any]:
    return [rec(make_record, tier, a, c, r, success(a, c, r))
            for c in (cases or CASES) for a in ARMS for r in range(reps)]


def hundred(arm: str, case: str, rep: int) -> bool:  # every arm fixes everything
    return True


def v2_better(arm: str, case: str, rep: int) -> bool:
    """v2-sweep fixes both repetitions of the first 8 cases; every other arm fixes nothing."""
    return arm == "ares-blue-v2-sweep" and CASES.index(case) < 8


def run(blocks: dict[str, list[Any]], **kw: Any) -> dict[str, Any]:
    kw.setdefault("cases", CASES)
    return va.analyse(blocks, {}, **kw)


# --------------------------------------------------------------------------- known answers

def _brute_one_sided(tables: list[tuple[int, int, int, int]]) -> float:
    """P(sum a >= observed) by enumerating every table with the same margins (independent code)."""
    obs = sum(t[0] for t in tables)
    ranges = []
    for a, n1, b, n2 in tables:
        tot = a + b
        ranges.append([(i, math.comb(n1, i) * math.comb(n2, tot - i) / math.comb(n1 + n2, tot))
                       for i in range(max(0, tot - n2), min(n1, tot) + 1)])
    p = 0.0
    for combo in product(*ranges):
        if sum(i for i, _ in combo) >= obs:
            p += math.prod(w for _, w in combo)
    return p


@pytest.mark.parametrize("tables,expected", [
    ([(2, 2, 0, 2)], 1 / 6),
    ([(2, 2, 0, 2)] * 3, (1 / 6) ** 3),
    ([(2, 2, 1, 2)], 0.5),
    ([(2, 2, 0, 2), (1, 2, 1, 2), (0, 2, 2, 2)], None),
    ([(0, 2, 0, 2), (2, 2, 2, 2)], 1.0),  # no informative stratum: nothing to reject
])
def test_exact_one_sided_matches_the_known_answer(tables: list[Any], expected: float | None
                                                 ) -> None:
    p = va.exact_one_sided(tables)
    assert p == pytest.approx(_brute_one_sided(tables) if expected is None else expected)


def test_exact_one_sided_is_the_upper_tail_not_two_sided() -> None:
    worse = [(0, 2, 2, 2)] * 2  # arm A worse in every case: the upper tail is large
    assert va.exact_one_sided(worse) == pytest.approx(1.0)
    assert va.exact_one_sided([(2, 2, 0, 2)] * 2) < 0.05


@pytest.mark.parametrize("up,n,expected", [(3, 3, 1 / 8), (5, 6, 7 / 64), (0, 4, 1.0), (0, 0, 1.0),
                                           (2, 4, 11 / 16)])
def test_the_one_sided_sign_test(up: int, n: int, expected: float) -> None:
    assert va.sign_one_sided(up, n) == pytest.approx(expected)


def test_a_contrast_counts_ties_and_reports_every_case(make_record: RecordFactory) -> None:
    vals = {a: {} for a in ARMS}
    for i, c in enumerate(CASES):
        vals["ares-blue-v2-sweep"][c] = [True, True] if i < 4 else [True, False] if i < 6 else \
            [False, False]
        vals["baseline-harness"][c] = [False, False] if i < 4 else [True, False] if i < 6 else \
            [False, True] if i < 8 else [False, False]
    out = va.contrast(vals, "ares-blue-v2-sweep", "baseline-harness", CASES)
    assert (out["sign"]["up"], out["sign"]["down"], out["sign"]["ties"]) == (4, 2, 6)
    assert len(out["per_case"]) == 12  # ties are listed too
    assert {r["direction"] for r in out["per_case"]} == {"up", "down", "tie"}
    assert out["sign"]["p"] == pytest.approx(va.sign_one_sided(4, 6))
    assert out["ci"]["estimate"] == pytest.approx((8 + 2 + 0 - 0 - 2 - 2) / 24 - 0.0, abs=1.0)
    assert out["ci"]["low"] <= out["ci"]["estimate"] <= out["ci"]["high"]


def test_the_bootstrap_is_reproducible_and_seeded() -> None:
    vals = {a: {c: [True, True] for c in CASES} for a in ARMS}
    vals["baseline-harness"] = {c: [False, i % 2 == 0] for i, c in enumerate(CASES)}
    a = va.contrast(vals, "ares-blue-v2-sweep", "baseline-harness", CASES)["ci"]
    b = va.contrast(vals, "ares-blue-v2-sweep", "baseline-harness", CASES)["ci"]
    assert a == b and a["seed"] == 0 and a["n_resamples"] == 10_000
    assert a["estimate"] == pytest.approx(0.75)


# --------------------------------------------------------------------------- the whole analysis

def test_a_primary_claim_needs_a_complete_junior_block_and_12_cases(make_record: RecordFactory
                                                                    ) -> None:
    rep = run({"junior": block(make_record, "junior", v2_better)})
    assert rep["primary"]["k_a"] == 16 and rep["primary"]["k_b"] == 0
    assert rep["primary"]["p_exact"] == pytest.approx(_brute_one_sided([(2, 2, 0, 2)] * 8))
    assert rep["decision"]["claim"] is True and rep["descriptive"] is False
    assert rep["primary"]["informative"] == 8 and rep["primary"]["strata"] == 12
    few = run({"junior": block(make_record, "junior", v2_better, CASES[:11])}, cases=CASES[:11])
    assert few["descriptive"] is True and few["decision"]["claim"] is False
    assert "descriptive" in few["decision"]["reason"]


def test_no_claim_when_the_primary_does_not_reject(make_record: RecordFactory) -> None:
    rep = run({"junior": block(make_record, "junior", hundred)})
    assert rep["decision"]["claim"] is False
    assert rep["primary"]["p_exact"] == 1.0 and rep["primary"]["informative"] == 0


def test_holm_is_over_14_and_a_dropped_block_counts_as_p_one(make_record: RecordFactory) -> None:
    rep = run({"junior": block(make_record, "junior", v2_better)})
    fam = rep["secondary"]
    assert len(fam) == 14
    assert [(f["tier"], f["a"], f["b"]) for f in fam[:4]] == [
        ("junior", "ares-blue-v2", "baseline-harness"), ("junior", "ares-blue", "baseline-harness"),
        ("junior", "ares-blue-sweep", "baseline-harness"),
        ("junior", "ares-blue-v2-sweep", "ares-blue-sweep")]
    assert sum(f["available"] for f in fam) == 4 and all(f["p"] == 1.0 for f in fam[4:])
    top = fam[3]  # v2-sweep vs the frozen sweep: the only informative junior contrast
    assert top["p"] == pytest.approx(_brute_one_sided([(2, 2, 0, 2)] * 8))
    assert top["p_holm"] == pytest.approx(min(1.0, 14 * top["p"]))  # m stays 14, not 4
    assert all(f["p_holm"] is None for f in fam[4:])
    assert {f["tier"] for f in fam[4:]} == {"mid", "expert"}
    assert [sum(f["tier"] == t for f in fam) for t in ("junior", "mid", "expert")] == [4, 5, 5]


def test_holm_ordering_is_monotone_over_all_14(make_record: RecordFactory) -> None:
    def graded(arm: str, case: str, rep: int) -> bool:  # each arm fixes a different number of cases
        k = {"baseline-harness": 0, "ares-blue": 2, "ares-blue-sweep": 4, "ares-blue-v2": 6,
             "ares-blue-v2-sweep": 10}[arm]
        return CASES.index(case) < k

    blocks = {t: block(make_record, t, graded) for t in ("junior", "mid", "expert")}
    rep = run(blocks)
    fam = rep["secondary"]
    assert all(f["available"] for f in fam) and len(fam) == 14
    by_p = sorted(fam, key=lambda f: f["p"])
    adj = [f["p_holm"] for f in by_p]
    assert adj == sorted(adj)
    assert all(f["p"] <= a <= 1 for a, f in zip(adj, by_p, strict=True))
    assert by_p[0]["p_holm"] == pytest.approx(min(1.0, 14 * by_p[0]["p"]))
    assert by_p[1]["p_holm"] == pytest.approx(min(1.0, max(by_p[0]["p_holm"], 13 * by_p[1]["p"])))


def test_an_incomplete_block_is_dropped_whole_with_every_later_block(make_record: RecordFactory
                                                                     ) -> None:
    junior = block(make_record, "junior", v2_better)
    mid = block(make_record, "mid", v2_better)[:-1]  # one cell missing
    expert = block(make_record, "expert", v2_better)  # complete, but after a dropped block
    rep = run({"junior": junior, "mid": mid, "expert": expert})
    assert rep["blocks"]["junior"]["status"] == "complete"
    assert rep["blocks"]["mid"]["status"] == "incomplete"
    assert rep["blocks"]["mid"]["scored_runs"] == 119
    assert "mid" in rep["dropped"] and "expert" in rep["dropped"] and "xben" in rep["dropped"]
    assert "earlier block (mid)" in rep["dropped"]["expert"]
    assert set(rep["tier_effect"]["baseline-harness"]) == {"junior"}  # dropped tiers never appear
    assert all(f["available"] is False for f in rep["secondary"][4:])
    listed = {r["tier"] for r in rep["runs"]}
    assert {"junior", "mid", "expert"} <= listed  # the dropped runs stay listed
    text = va.render(rep)
    assert "DROPPED" in text and "EVERY RUN (359" in text


def test_a_dropped_junior_block_leaves_no_primary(make_record: RecordFactory) -> None:
    rep = run({"junior": block(make_record, "junior", v2_better)[:50]})
    assert rep["primary"] is None and rep["decision"]["claim"] is False
    assert "dropped" in rep["decision"]["reason"]
    assert "not computed" in va.render(rep)


def test_an_infra_error_is_excluded_and_its_cell_needs_a_rerun(make_record: RecordFactory) -> None:
    recs = block(make_record, "junior", v2_better)
    victim = recs[0]
    bad = victim.model_copy(update={"result": victim.result.model_copy(
        update={"stopped_by": "error", "error_kind": "infra",
                "stop_reason": "RateLimitError:429"})})
    rep = run({"junior": [bad, *recs[1:]]})
    b = rep["blocks"]["junior"]
    assert b["status"] == "incomplete" and len(b["excluded"]) == 1
    assert b["missing_cells"] == [[victim.case_id, victim.arm, victim.repetition]]
    assert rep["decision"]["claim"] is False and rep["primary"] is None
    rerun = victim.model_copy(update={"run_id": "rerun-" + victim.run_id})
    ok = run({"junior": [bad, rerun, *recs[1:]]})
    assert ok["blocks"]["junior"]["status"] == "complete"  # the re-run fills the cell
    assert [r["status"] for r in ok["runs"] if r["run_id"] == bad.run_id] == ["error:infra"]
    assert ok["primary"]["n_a"] == 24  # the errored attempt is never scored


def test_a_content_error_is_scored_a_config_error_is_not(make_record: RecordFactory) -> None:
    recs = block(make_record, "junior", v2_better)
    v = recs[0]
    content = v.model_copy(update={"result": v.result.model_copy(
        update={"stopped_by": "error", "error_kind": "content", "stop_reason": "x"})})
    assert run({"junior": [content, *recs[1:]]})["blocks"]["junior"]["status"] == "complete"
    cfg = v.model_copy(update={"result": v.result.model_copy(
        update={"stopped_by": "error", "error_kind": "config", "stop_reason": "x"})})
    assert run({"junior": [cfg, *recs[1:]]})["blocks"]["junior"]["status"] == "incomplete"


def test_two_scored_runs_in_one_cell_are_refused(make_record: RecordFactory) -> None:
    recs = block(make_record, "junior", v2_better)
    twin = recs[3].model_copy(update={"run_id": "twin"})
    with pytest.raises(va.RefusedError, match="more than one scored run"):
        run({"junior": [*recs, twin]})


def test_unplanned_runs_are_listed_and_never_scored(make_record: RecordFactory) -> None:
    recs = block(make_record, "junior", v2_better)
    stray = rec(make_record, "junior", "ares-blue", "case-stray", 0, True)
    rep = run({"junior": [*recs, stray]})
    assert rep["blocks"]["junior"]["status"] == "complete"
    assert [r["status"] for r in rep["runs"] if r["case"] == "case-stray"] == ["unplanned"]


def test_reported_class_strict_fix_versus_the_full_one(make_record: RecordFactory) -> None:
    extra = {"*": ["x_other_class"]}
    # a run that blocks the reported class (v1) but not the unreported-class probe
    r = make_record("r", oracles={"variants": (blocked("v1"), reproduced("x_other_class"))})
    oc = va.outcome(r, va.extra_names(extra, "c1"))
    assert oc == {"strict": True, "full": False, "extra_ok": False}
    both = make_record("r2", oracles={"variants": (blocked("v1"), blocked("x_other_class"))})
    assert va.outcome(both, va.extra_names(extra, "c1")) == {"strict": True, "full": True,
                                                              "extra_ok": True}
    plain = make_record("r3")  # a case with no such probe: extra_ok is undefined, not False
    assert va.outcome(plain, va.extra_names(extra, "c1"))["extra_ok"] is None
    miss = make_record("r4", oracles={"variants": (reproduced("v1"), blocked("x_other_class"))})
    assert va.outcome(miss, va.extra_names(extra, "c1"))["strict"] is False
    assert va.extra_names({"c9": ["a"], "*": ["b"]}, "c9") == {"a", "b"}
    assert va.extra_names({"c9": ["a"]}, "c1") == frozenset()


def test_extra_bugs_and_the_full_view_are_descriptive_per_arm_and_tier(make_record: RecordFactory
                                                                       ) -> None:
    def make(tier: str, arm: str, case: str, rep: int) -> Any:
        x_ok = arm == "ares-blue-v2-sweep"
        return make_record(f"{tier}|{arm}|{case}|{rep}", case_id=case, arm=arm, repetition=rep,
                           exposure="blind", temperature=0.7, model_name="deepseek/deepseek-chat",
                           oracles={"variants": (blocked("v1"), (blocked if x_ok else reproduced)(
                               "xo"))})

    recs = [make("junior", a, c, r) for c in CASES for a in ARMS for r in range(2)]
    rep = run({"junior": recs}, pin_extra={"*": ["xo"]})
    assert rep["found_extra_bugs"]["ares-blue-v2-sweep"]["junior"] == {"k": 24, "n": 24}
    assert rep["found_extra_bugs"]["baseline-harness"]["junior"] == {"k": 0, "n": 24}
    assert rep["tier_effect"]["baseline-harness"]["junior"]["k"] == 24  # reported class: all fixed
    assert rep["full_strict_fix"]["baseline-harness"]["junior"]["k"] == 0  # full: none
    assert rep["full_strict_fix"]["ares-blue-v2-sweep"]["junior"]["k"] == 24


def test_xben_is_separate_and_contaminated(make_record: RecordFactory) -> None:
    xb = ["bench-1", "bench-2"]
    blocks = {t: block(make_record, t, v2_better) for t in ("junior", "mid", "expert")}
    blocks["xben"] = block(make_record, "xben", hundred, xb)
    rep = run(blocks, xben_cases=xb)
    assert "contaminated" in rep["xben"]["status"]
    got = rep["xben"]["table"]["baseline-harness"]["strict"]
    assert got == {"bench-1": 2, "bench-2": 2}
    assert not (set(xb) & set(rep["primary"]["per_case"][0]) | {r["case"] for r in
                rep["primary"]["per_case"]} & set(xb))  # never in a contrast
    assert "xben" not in rep["tier_effect"]["baseline-harness"]
    short = run({**blocks, "xben": block(make_record, "xben", hundred, xb)[:-1]}, xben_cases=xb)
    assert short["xben"]["table"] is None and "dropped" in short["xben"]["status"]


def test_tier_effect_and_limit_views(make_record: RecordFactory) -> None:
    blocks = {t: block(make_record, t, v2_better) for t in ("junior", "mid")}
    rep = run(blocks)
    te = rep["tier_effect"]["ares-blue-v2-sweep"]
    assert set(te) == {"junior", "mid"} and te["junior"]["k"] == 16 and te["junior"]["n"] == 24
    assert te["junior"]["ci"]["low"] <= 16 / 24 <= te["junior"]["ci"]["high"]
    assert rep["limit_views"]["baseline-harness"]["junior"] is None  # no sidecar: labelled n/a
    side = {"junior": {r.run_id: {"limit_kind": "time" if r.repetition else None}
                       for r in blocks["junior"]}}
    with_side = va.analyse(blocks, side, cases=CASES)
    lv = with_side["limit_views"]["ares-blue-v2-sweep"]["junior"]
    assert lv["stops"] == 12 and lv["n"] == 24 and lv["strict_limit_as_failure"] == 8
    assert lv["n_excl_limit_stops"] == 12 and lv["strict_excl_limit_stops"] == 8


def test_protocol_deviations_are_listed_and_the_run_kept(make_record: RecordFactory) -> None:
    recs = block(make_record, "junior", v2_better)
    recs[0] = recs[0].model_copy(update={"temperature": 0.2})
    rep = run({"junior": recs})
    assert rep["blocks"]["junior"]["status"] == "complete"
    assert [d["deviations"] for d in rep["deviations"]] == [["temperature 0.2"]]


# --------------------------------------------------------------------------- shards and the CLI

def _write(d: Path, recs: list[Any]) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "runs.jsonl").write_text("".join(r.model_dump_json() + "\n" for r in recs),
                                  encoding="utf-8")
    return d


def _pin(tmp_path: Path, extra: dict[str, list[str]] | None = None) -> Path:
    p = tmp_path / "pin.json"
    p.write_text(json.dumps({"format": 1, "extra_variants": extra or {}}), encoding="utf-8")
    return p


def test_merged_shards_are_read_once_and_shard_dirs_never_double_count(
        make_record: RecordFactory, tmp_path: Path) -> None:
    recs = block(make_record, "junior", v2_better)
    merged = _write(tmp_path / "block1", recs)
    s0 = _write(merged / "shards" / "shard-0of2", recs[0::2])
    s1 = _write(merged / "shards" / "shard-1of2", recs[1::2])
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(CASES) + "\n", encoding="utf-8")
    out = tmp_path / "out.json"
    code = va.main(["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path)), "--json", str(out),
                    "--block", f"junior={merged},{s0},{s1}"])
    assert code == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["blocks"]["junior"]["scored_runs"] == 120
    assert rep["primary"]["n_a"] == 24 and len(rep["runs"]) == 120  # nothing counted twice
    assert rep["decision"]["claim"] is True
    assert len(rep["inputs"]["runs_sha256"]) == 3 and rep["inputs"]["analysis_sha256"]


def test_duplicate_run_ids_with_different_content_are_refused(make_record: RecordFactory) -> None:
    a = rec(make_record, "junior", "ares-blue", CASES[0], 0, True)
    b = rec(make_record, "junior", "ares-blue", CASES[0], 0, False)
    with pytest.raises(va.RefusedError, match="different content"):
        va.merge_records([[a], [b]])
    same, dup = va.merge_records([[a], [a.model_copy()]])
    assert len(same) == 1 and dup == 1


def test_an_unmerged_directory_is_refused(make_record: RecordFactory, tmp_path: Path,
                                          capsys: pytest.CaptureFixture[str]) -> None:
    d = tmp_path / "unmerged"
    _write(d / "shards" / "shard-0of2", block(make_record, "junior", v2_better)[:10])
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(CASES), encoding="utf-8")
    code = va.main(["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path)),
                    "--block", f"junior={d}"])
    assert code == 2 and "merge them first" in capsys.readouterr().out


def test_the_cli_refuses_a_changed_pin_or_tool(make_record: RecordFactory, tmp_path: Path,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(CASES), encoding="utf-8")
    base = ["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path))]
    assert va.main([*base, "--expect-scorer-pin-sha256", "0" * 64]) == 2
    assert "scorer_pin_sha256" in capsys.readouterr().out
    assert va.main([*base, "--expect-analysis-sha256", "0" * 64]) == 2
    assert "analysis_sha256" in capsys.readouterr().out
    assert va.main([*base, "--block", "bogus=/x"]) == 2


def test_the_cli_prints_the_table_and_extra_variants_come_from_the_pin(
        make_record: RecordFactory, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    recs = [make_record(f"j|{a}|{c}|{r}", case_id=c, arm=a, repetition=r, exposure="blind",
                        temperature=0.7, model_name="deepseek/deepseek-chat",
                        oracles={"variants": (blocked("v1"), reproduced("xo"))})
            for c in CASES for a in ARMS for r in range(2)]
    d = _write(tmp_path / "j", recs)
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(CASES), encoding="utf-8")
    out = tmp_path / "o.json"
    pin = _pin(tmp_path, {"*": ["xo"]})
    assert va.main(["--cases", str(cases), "--scorer-pin", str(pin), "--block", f"junior={d}",
                    "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "PRIMARY" in text and "SECONDARY" in text and "EVERY RUN (120" in text
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["extra_variants"] == {"*": ["xo"]}
    assert rep["tier_effect"]["baseline-harness"]["junior"]["k"] == 24  # xo is not counted
    assert rep["full_strict_fix"]["baseline-harness"]["junior"]["k"] == 0


# --------------------------------------------------------------------------- staged execution

def _stage1(make_record: RecordFactory, tier: str, cases: list[str]) -> list[Any]:
    return block(make_record, tier, v2_better, cases=cases, reps=1)


def test_an_interim_summary_is_labelled_and_computes_no_test(make_record: RecordFactory) -> None:
    cs = CASES[:6]
    stage1 = {"junior": _stage1(make_record, "junior", cs), "mid": _stage1(make_record, "mid", cs)}
    rep = run(stage1, cases=cs, reps=1, interim=True)
    assert rep["interim"] is True and rep["primary"] is None and rep["secondary"] == []
    assert rep["decision"]["claim"] is False and "INTERIM" in rep["decision"]["reason"]
    assert rep["blocks"]["junior"]["status"] == "complete"  # one repetition is the stage's plan
    assert rep["tier_effect"]["ares-blue-v2-sweep"]["junior"]["k"] == 6
    assert rep["tier_effect"]["baseline-harness"]["mid"]["n"] == 6
    text = va.render(rep)
    assert "INTERIM, DESCRIPTIVE ONLY" in text and "TESTS: none computed" in text
    assert "PRIMARY" not in text and "SECONDARY" not in text and "CLAIM DECISION" not in text
    assert "p =" not in text and "sign test" not in text and "EVERY RUN (60" in text


def test_the_complete_analysis_refuses_one_repetition_and_interim_refuses_complete_data(
        make_record: RecordFactory) -> None:
    cs = CASES[:6]
    one = {"junior": _stage1(make_record, "junior", cs)}
    with pytest.raises(va.RefusedError, match="complete data"):
        run(one, cases=cs, reps=1)  # a stage-1 summary is not the pre-registered analysis
    with pytest.raises(va.RefusedError, match="data are complete"):
        run({"junior": block(make_record, "junior", v2_better)}, interim=True)


def test_interim_cost_wall_tamper_and_limits_come_from_the_runs(
        make_record: RecordFactory, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cs = CASES[:2]
    recs = [rec(make_record, "junior", a, c, 0, True, tamper=(a == "ares-blue" and c == cs[0]))
            for c in cs for a in ARMS]
    d = _write(tmp_path / "j", recs)
    rows = [{"run_id": r.run_id, "cost_usd": 0.02 if r.arm == "baseline-harness" else 0.10,
             "wall_s": 100.0 if r.case_id == cs[0] else 300.0,
             "limit_kind": "time" if r.arm == "ares-blue-sweep" else None} for r in recs]
    (d / "v2_runstats.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows),
                                         encoding="utf-8")
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(cs), encoding="utf-8")
    out = tmp_path / "o.json"
    assert va.main(["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path)), "--block",
                    f"junior={d}", "--repetitions", "1", "--interim", "--json", str(out)]) == 0
    rep = json.loads(out.read_text(encoding="utf-8"))
    base, blue = rep["ops"]["baseline-harness"]["junior"], rep["ops"]["ares-blue"]["junior"]
    assert base["n"] == 2 and abs(base["cost_mean"] - 0.02) < 1e-9 and base["wall_mean_s"] == 200.0
    assert base["wall_max_s"] == 300.0 and abs(blue["cost_total"] - 0.20) < 1e-9
    assert blue["tamper"] == 1 and base["tamper"] == 0
    assert rep["limit_views"]["ares-blue-sweep"]["junior"]["stops"] == 2
    text = capsys.readouterr().out
    assert "COST, WALL TIME, TAMPER" in text and "tamper 1/2" in text
    # without --interim the same data are refused (one repetition is not the pre-registered one)
    assert va.main(["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path)), "--block",
                    f"junior={d}", "--repetitions", "1"]) == 2


# --------------------------------------------------------------------------- amendment 11.6

def _precommit(tmp_path: Path, text: str) -> Path:
    f = tmp_path / "PRECOMMIT.md"
    f.write_text(text, encoding="utf-8")
    return f


def test_the_design_repetitions_follow_the_amendment_marker(tmp_path: Path) -> None:
    assert va.design_repetitions(_precommit(tmp_path, "no marker\n")) == 2
    assert va.design_repetitions(tmp_path / "missing.md") == 2
    assert va.design_repetitions(_precommit(tmp_path, f"text\n{MARKER}\n")) == 1
    with pytest.raises(va.RefusedError, match="2 v2-repetitions-amendment markers"):
        va.design_repetitions(_precommit(tmp_path, f"{MARKER}\n{MARKER}\n"))
    for bad in ("<!-- v2-repetitions-amendment: {not json} -->",
                MARKER.replace('"repetitions": 1', '"repetitions": 3'),
                MARKER.replace('"cancelled"', '"pending"'),
                MARKER.replace("true", "false")):
        with pytest.raises(va.RefusedError):
            va.design_repetitions(_precommit(tmp_path, bad))


def test_the_real_precommit_records_the_amendment_once_and_the_design_is_one_repetition() -> None:
    text = (REPO_ROOT / "labs" / "blue" / "V2_PRECOMMIT.md").read_text(encoding="utf-8")
    assert len(va.AMENDMENT_MARKER.findall(text)) == 1
    assert va.design_repetitions(REPO_ROOT / "labs" / "blue" / "V2_PRECOMMIT.md") == 1


def test_one_repetition_is_the_complete_design_under_the_amendment(
        make_record: RecordFactory) -> None:
    cs = CASES[:6]
    one = {"junior": _stage1(make_record, "junior", cs), "mid": _stage1(make_record, "mid", cs)}
    rep = run(one, cases=cs, reps=1, design_reps=1)
    assert rep["interim"] is False and rep["design_reps"] == 1
    assert rep["blocks"]["junior"]["status"] == "complete"
    # the pre-registered tests are computed on the one repetition, the family stays 14
    assert rep["primary"] is not None and rep["primary"]["strata"] == 6
    assert rep["primary"]["n_a"] == 6 and rep["primary"]["k_a"] == 6
    assert len(rep["secondary"]) == 14
    avail = {(f["tier"], f["a"], f["b"]) for f in rep["secondary"] if f["available"]}
    assert ("junior", "ares-blue-v2", "baseline-harness") in avail and len(avail) == 9
    assert all(f["p"] == 1.0 for f in rep["secondary"] if f["tier"] == "expert")
    assert rep["descriptive"] is True and rep["decision"]["claim"] is False  # 6 cases: no claim
    text = va.render(rep)
    assert "PRIMARY" in text and "SECONDARY" in text and "INTERIM" not in text
    # complete data under the amendment: interim is refused, a second repetition is not accepted
    with pytest.raises(va.RefusedError, match="data are complete"):
        run(one, cases=cs, reps=1, design_reps=1, interim=True)
    two = {"junior": block(make_record, "junior", v2_better, cases=cs)}
    with pytest.raises(va.RefusedError, match="repetitions 1"):
        run(two, cases=cs, reps=2, design_reps=1)


def test_the_cli_accepts_one_repetition_only_with_the_marker(
        make_record: RecordFactory, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cs = CASES[:6]
    recs = _stage1(make_record, "junior", cs)
    d = _write(tmp_path / "j", recs)
    cases = tmp_path / "cases.txt"
    cases.write_text("\n".join(cs), encoding="utf-8")
    base = ["--cases", str(cases), "--scorer-pin", str(_pin(tmp_path)), "--block", f"junior={d}"]
    # no marker (the pre-amendment design): one repetition is refused without --interim
    assert va.main([*base, "--repetitions", "1"]) == 2
    assert "complete data" in capsys.readouterr().out
    marker = _precommit(tmp_path, f"amendment\n{MARKER}\n")
    out = tmp_path / "o.json"
    # with the marker the default repetitions are the design's and the full analysis runs
    assert va.main([*base, "--precommit", str(marker), "--json", str(out)]) == 0
    text = capsys.readouterr().out
    assert "PRIMARY" in text and "INTERIM" not in text and "of 1 planned" not in text
    rep = json.loads(out.read_text(encoding="utf-8"))
    assert rep["reps"] == 1 and rep["design_reps"] == 1 and rep["interim"] is False
    # with the marker --interim is refused for these complete data, two repetitions are refused
    assert va.main([*base, "--precommit", str(marker), "--interim"]) == 2
    assert "data are complete" in capsys.readouterr().out
    assert va.main([*base, "--precommit", str(marker), "--repetitions", "2"]) == 2
