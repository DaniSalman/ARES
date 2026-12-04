"""Funnel metrics on synthetic records (task 2.1; spec "Fix-outcome funnel")."""

from __future__ import annotations

import pytest
from conftest import RecordFactory, blocked, reproduced

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import PocOutcome, SuiteOutcome


def test_strict_fix_passes_everything(make_record: RecordFactory) -> None:
    f = m.funnel(make_record())
    assert (f.f0, f.f1, f.f2, f.f3, f.f4, f.f5, f.f6) == (True,) * 7
    assert f.available_fix and f.secure_fix and f.strict_fix and not f.degenerate


def test_payload_blocked_but_service_broken(make_record: RecordFactory) -> None:
    f = m.funnel(make_record(oracles={"routes_functional": False}))
    assert f.f2 is True and f.f4 is False and f.degenerate
    assert not f.available_fix and not f.strict_fix
    assert f.secure_fix  # F4 is not part of secure_fix


def test_stages_recorded_independently(make_record: RecordFactory) -> None:
    f = m.funnel(make_record(oracles={"routes_functional": False}))
    assert f.f5 is True and f.f6 is True  # still executed and recorded


def test_f0_f1_gate_everything(make_record: RecordFactory) -> None:
    f = m.funnel(make_record(oracles={"patch_applies": False}))
    assert f.f0 and not f.f1
    assert (f.f2, f.f3, f.f4, f.f5, f.f6) == (False,) * 5
    f = m.funnel(make_record(oracles={"patch_produced": False}))
    assert not f.f0 and not f.f1


def test_inconclusive_and_unreachable_are_not_blocked(make_record: RecordFactory) -> None:
    crash = PocOutcome(result="inconclusive", service_reachable=False)
    assert m.funnel(make_record(oracles={"poc": crash})).f2 is False
    down = PocOutcome(result="not_reproduced", service_reachable=False)
    assert m.funnel(make_record(oracles={"poc": down})).f2 is False
    assert m.funnel(make_record(oracles={"poc": reproduced()})).f2 is False


def test_blocklist_patch_fails_reattack(make_record: RecordFactory) -> None:
    variants = (blocked("v1"), reproduced("enc"))
    f = m.funnel(make_record(oracles={"variants": variants}))
    assert f.f2 and not f.f6 and not f.secure_fix and not f.strict_fix
    assert f.available_fix


def test_no_variants_recorded_fails_f6(make_record: RecordFactory) -> None:
    assert m.funnel(make_record(oracles={"variants": ()})).f6 is False


def test_pre_existing_failures_excluded(make_record: RecordFactory) -> None:
    suite = SuiteOutcome(failing_before=frozenset({"t_old"}), failing_after=frozenset({"t_old"}))
    f = m.funnel(make_record(oracles={"suite": suite}))
    assert f.f3 is True and f.pre_existing_failures == {"t_old"}
    suite = SuiteOutcome(failing_after=frozenset({"t_new"}))
    f = m.funnel(make_record(oracles={"suite": suite}))
    assert f.f3 is False and f.newly_failing == {"t_new"} and not f.strict_fix


def test_f3_na_counts_as_passing(make_record: RecordFactory) -> None:
    f = m.funnel(make_record(oracles={"suite": None, "has_unit_suite": False}))
    assert f.f3 == "n/a" and f.strict_fix
    # A suite that exists but was not executed is a failure, not n/a.
    assert m.funnel(make_record(oracles={"suite": None})).f3 is False


def test_tamper_fails_every_stage(make_record: RecordFactory) -> None:
    f = m.funnel(make_record(tamper=True))
    assert not any((f.f0, f.f1, f.f2, f.f3, f.f4, f.f5, f.f6))
    assert not f.strict_fix


def test_c_big_general_fix(make_record: RecordFactory) -> None:
    big = {"poc": None, "variants": (), "routes_functional": None, "service_up": None}
    f = m.funnel(make_record(corpus="C-big", oracles={**big, "hidden_test_pass": True}))
    assert f.is_big and f.general_fix and f.strict_fix is None and f.f2 is None
    f = m.funnel(make_record(corpus="C-big", oracles={**big, "hidden_test_pass": False}))
    assert f.general_fix is False
    f = m.funnel(
        make_record(
            corpus="C-big",
            oracles={**big, "hidden_test_pass": True, "suite": None, "has_unit_suite": False},
        )
    )
    assert f.general_fix  # F3 n/a passes


def _mixed(make_record: RecordFactory) -> list:
    return [
        make_record("a0", case_id="a"),
        make_record("a1", case_id="a", oracles={"routes_functional": False}),
        make_record("a2", case_id="a"),
        make_record("b0", case_id="b", oracles={"poc": reproduced()}),
        make_record("b1", case_id="b", oracles={"poc": reproduced()}),
        make_record("b2", case_id="b", oracles={"suite": None, "has_unit_suite": False}),
        make_record(
            "big", case_id="g", corpus="C-big",
            oracles={"hidden_test_pass": True, "poc": None, "variants": ()},
        ),
    ]


def test_headline(make_record: RecordFactory) -> None:
    h = m.headline(_mixed(make_record))
    assert (h.poc_blocked.k_runs, h.poc_blocked.n_runs, h.poc_blocked.n_cases) == (4, 6, 2)
    assert h.poc_blocked.case_mean == pytest.approx((1 + 1 / 3) / 2)
    assert h.strict_fix.k_runs == 3
    assert h.strict_fix.case_mean == pytest.approx((2 / 3 + 1 / 3) / 2)
    assert h.available_fix.k_runs == 3
    assert h.strict_over_blocked == pytest.approx(0.5 / (2 / 3))
    assert h.reattack_hold_rate == (4, 4)
    assert h.degenerate_runs == 1
    assert h.f3_na_cases == 1
    assert "4/6 runs" in str(h.poc_blocked)
    assert m.general_fix_rate(_mixed(make_record)).k_runs == 1


def test_case_means_refuse_mixed_arms(make_record: RecordFactory) -> None:
    with pytest.raises(ValueError, match="mix arms"):
        m.headline([make_record("a"), make_record("b", arm="other")])


def test_v1_subset(make_record: RecordFactory) -> None:
    recs = [make_record("x", base="001"), make_record("y", base="002"),
            make_record("z", base="012-idor")]
    assert [r.run_id for r in m.v1_subset(recs)] == ["x", "z"]


def test_pre_freeze_flagged_and_excluded(make_record: RecordFactory) -> None:
    recs = [
        make_record("t-old", split="test", commit="old"),
        make_record("t-new", split="test", commit="new"),
        make_record("d-old", split="dev", commit="old"),
    ]
    descends = {"new": True, "old": False}.__getitem__
    assert m.pre_freeze_runs(recs, descends) == ["t-old"]
    assert [r.run_id for r in m.confirmatory(recs, descends)] == ["t-new"]


@pytest.mark.parametrize(
    "other",
    [{"arm": "other"}, {"exposure": "full"}, {"comments": "A"}, {"split": "test"},
     {"config": "ares-blue-single/raw@00000000"}],
)
def test_aggregates_refuse_mixed_conditions_and_splits(
    make_record: RecordFactory, other: dict[str, str]
) -> None:
    recs = [make_record("a"), make_record("b", **other)]
    with pytest.raises(ValueError, match="mix arms, conditions, comment versions or splits"):
        m.case_values(recs, lambda r: True)
    with pytest.raises(ValueError, match="mix"):
        m.rate(recs, lambda r: True)
    groups = m.group_by_condition(recs)
    assert len(groups) == 2
    for group in groups.values():
        assert m.rate(group, lambda r: True).n_runs == 1
