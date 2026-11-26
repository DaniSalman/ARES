"""M2-fix V4: config identity in aggregation, champion selection and its coverage rule."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from conftest import RecordFactory, reproduced

from ares.eval.blue import arms
from ares.eval.blue import metrics as m
from ares.eval.blue.confirmatory import CHAMPION, ConfirmatoryRefusedError, confirmatory_analysis
from ares.eval.blue.protocol import Budget, RunRecord
from ares.eval.blue.report import comparability, summarize
from ares.eval.blue.select import IncompleteScreenError, check_screen, select_champion

B1 = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900, max_retest_calls=0)
B2 = Budget(max_tokens=500_000, max_tool_calls=40, max_wall_s=900, max_retest_calls=0)
CASES = ("d1", "d2", "d3", "d4")


SINGLE_PHASED = ("ares-blue-single", "ares-blue-phased")  # the planned arms (explicit)

def _screen(make_record: RecordFactory, arm: str, policy: str = "raw", *,
            fixed: dict[str, int] | None = None, reps: int = 3,
            cases: tuple[str, ...] = CASES, **over: Any) -> list[RunRecord]:
    """``reps`` runs of every case; ``fixed[case]`` of them are strict fixes."""
    fixed = fixed if fixed is not None else {}
    out = []
    for case in cases:
        for rep in range(reps):
            ok = rep < fixed.get(case, reps)
            fields: dict[str, Any] = {
                "case_id": case, "arm": arm, "repetition": rep, "temperature": 0.7,
                "model_name": "m", "config": f"{arm}/{policy}@0000000{len(policy)}",
                "budget": B1, "cost_usd": 1.0, **over}
            if not ok:
                fields["oracles"] = {"poc": reproduced()}
            out.append(make_record(f"{arm}/{policy}:{case}:{rep}", **fields))
    return out


# ------------------------------------------------------------------ aggregation


def test_condition_key_separates_configs_and_budgets(make_record: RecordFactory) -> None:
    a = make_record("a", config="x/raw@1", budget=B1)
    b = make_record("b", config="x/raw@1", budget=B2)
    c = make_record("c", config="x/spotlight@2", budget=B1)
    assert len({m.condition_key(r) for r in (a, b, c)}) == 3
    with pytest.raises(ValueError, match="configurations or budgets"):
        m.case_means([a, b], lambda r: True)


def test_report_refuses_one_arm_label_spanning_two_configs(make_record: RecordFactory) -> None:
    recs = [make_record("a", arm="ares-blue-single", config="ares-blue-single/raw@1"),
            make_record("b", arm="ares-blue-single", config="ares-blue-single/spotlight@2")]
    with pytest.raises(m.MixedConfigError, match="ares-blue-single"):
        summarize(recs)
    with pytest.raises(m.MixedConfigError):
        summarize([make_record("a", budget=B1), make_record("b", budget=B2)])


def test_report_conditions_name_the_config_and_budget(make_record: RecordFactory) -> None:
    rec = make_record("a", config="arm-x/raw@1", budget=B1)
    cond = summarize([rec])["conditions"][0]["condition"]
    assert cond["config"] == "arm-x/raw@1" and cond["budget_hash"] == rec.budget_hash


def test_comparability_is_mixed_across_budgets(make_record: RecordFactory) -> None:
    same = [make_record("a", budget=B1), make_record("b", arm="y", budget=B1)]
    assert not comparability(same)["mixed"]
    comp = comparability([make_record("a", budget=B1), make_record("b", arm="y", budget=B2)])
    assert comp["mixed"] and len(comp["budgets"]) == 2


def test_confirmatory_refuses_mixed_budgets(make_record: RecordFactory) -> None:
    recs = [make_record("a", arm=CHAMPION, split="test", exposure="blind", budget=B1,
                        temperature=0.7),
            make_record("b", arm="baseline-harness", split="test", exposure="blind",
                        budget=B2, temperature=0.7)]
    with pytest.raises(ConfirmatoryRefusedError, match="budgets"):
        confirmatory_analysis(recs, lambda _c: True)


# ------------------------------------------------------------------ champion selection


def test_champion_is_the_highest_strict_fix(make_record: RecordFactory) -> None:
    recs = (_screen(make_record, "ares-blue-single", fixed={"d1": 0, "d2": 0, "d3": 0})
            + _screen(make_record, "ares-blue-phased"))
    sel = select_champion(recs, CASES, planned_arms=SINGLE_PHASED, n_resamples=200)
    assert sel.champion.key[0] == "ares-blue-phased"
    assert sel.band == (sel.champion.key,)


def test_tie_band_prefers_the_simpler_arm(make_record: RecordFactory) -> None:
    # sweep fixes everything; single misses one case of four: one case's worth
    recs = (_screen(make_record, "ares-blue-sweep")
            + _screen(make_record, "ares-blue-single", fixed={"d1": 0}))
    sel = select_champion(recs, CASES, planned_arms=("ares-blue-single", "ares-blue-sweep"),
                          n_resamples=200)
    assert sel.scores[0].key[0] == "ares-blue-sweep"
    assert sel.champion.key[0] == "ares-blue-single"


def test_tie_breaks_on_cost_per_strict_fix(make_record: RecordFactory) -> None:
    recs = (_screen(make_record, "ares-blue-single", "raw", cost_usd=2.0)
            + _screen(make_record, "ares-blue-single", "spotlight", cost_usd=1.0))
    sel = select_champion(recs, CASES, planned_arms=("ares-blue-single",), n_resamples=200)
    assert sel.champion.key[1] == "ares-blue-single/spotlight@00000009"


@pytest.mark.parametrize("break_it, match", [
    (lambda r: r[:-1], "lacks 1 cell"),
    (lambda r: r + [r[0].model_copy(update={"run_id": "dup"})], "more than one run"),
    (lambda r: [x for x in r if x.case_id != "d4"], "lacks|planned dev case"),
    (lambda r: [x.model_copy(update={"model_name": "other"}) if x.arm.endswith("phased")
                else x for x in r], "mixes models"),
    (lambda r: [x.model_copy(update={"commit": "beef"}) if x.arm.endswith("phased")
                else x for x in r], "mixes code commits"),
    (lambda r: [x.model_copy(update={"temperature": 0.2}) if x.arm.endswith("phased")
                else x for x in r], "mixes temperatures"),
    (lambda r: [x.model_copy(update={"budget": B2}) if x.arm.endswith("phased")
                else x for x in r], "mixes budgets"),
    (lambda r: [x.model_copy(update={"config": None}) for x in r], "no config identity"),
])
def test_an_incomplete_or_unbalanced_screen_is_refused(
    make_record: RecordFactory, break_it: Any, match: str,
) -> None:
    recs = _screen(make_record, "ares-blue-single") + _screen(make_record, "ares-blue-phased")
    check_screen(recs, CASES)  # the intact screen is fine
    with pytest.raises(IncompleteScreenError, match=match):
        select_champion(break_it(recs), CASES, planned_arms=SINGLE_PHASED, n_resamples=50)


def test_a_screen_needs_three_repetitions_and_every_planned_case(
    make_record: RecordFactory,
) -> None:
    two = _screen(make_record, "ares-blue-single", reps=2)
    with pytest.raises(IncompleteScreenError, match="fewer than 3 repetitions"):
        check_screen(two, CASES)
    three = _screen(make_record, "ares-blue-single", cases=CASES[:3])
    with pytest.raises(IncompleteScreenError, match="planned dev case"):
        check_screen(three, CASES)


# ------------------------------------------------------------------ the frozen champion


def test_champion_is_registered_from_its_config_file_only_if_it_exists(
    tmp_path: Path,
) -> None:
    assert CHAMPION == arms.CHAMPION_NAME == "ares-blue"
    assert not arms.register_champion(tmp_path / "missing.yaml")
    path = tmp_path / "ares-blue.yaml"
    path.write_text("arm: ares-blue-phased\ncomment_policy: spotlight\n")
    try:
        assert arms.register_champion(path)
        arm = arms.get_arm(CHAMPION, arms.ArmContext(model_name="m"))
        assert arm.name == CHAMPION
        ident = arms.config_identity(CHAMPION, {})
        assert ident is not None and ident.startswith("ares-blue=ares-blue-phased/spotlight@")
    finally:
        arms._REGISTRY.pop(CHAMPION, None)
        arms._CHAMPION.pop(CHAMPION, None)
