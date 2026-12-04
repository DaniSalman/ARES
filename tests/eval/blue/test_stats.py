"""Statistics against known values (tasks 2.6a, 2.6b, 7.1b)."""

from __future__ import annotations

import pytest

from ares.eval.blue import stats as s


def test_wilson_known_values() -> None:
    lo, hi = s.wilson(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4) and hi == pytest.approx(0.7634, abs=1e-4)
    lo, hi = s.wilson(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = s.wilson(10, 10)
    assert lo == pytest.approx(0.7225, abs=1e-4) and hi == pytest.approx(1.0)
    with pytest.raises(ValueError):
        s.wilson(1, 0)


def test_bootstrap_resamples_whole_cases() -> None:
    per_case = {"a": [1.0, 1.0, 1.0], "b": [0.0, 0.0, 0.0]}
    ci = s.cluster_bootstrap(per_case, n_resamples=2000, seed=7)
    assert ci.estimate == 0.5 and ci.n_cases == 2
    # Whole-case resampling of 2 cases can only give means 0, .5, 1.
    assert (ci.low, ci.high) == (0.0, 1.0)


def test_bootstrap_is_seeded_and_uses_case_means() -> None:
    per_case = {f"c{i}": [float(i % 2), 1.0, float(i % 3 == 0)] for i in range(12)}
    a = s.cluster_bootstrap(per_case, n_resamples=3000, seed=1)
    b = s.cluster_bootstrap(per_case, n_resamples=3000, seed=1)
    assert a == b
    means = [sum(v) / 3 for v in per_case.values()]
    assert a.estimate == pytest.approx(sum(means) / len(means))
    assert a.low < a.estimate < a.high
    # Constant per-case means give a degenerate interval.
    flat = s.cluster_bootstrap({"x": [1, 0], "y": [0, 1]}, n_resamples=500, seed=3)
    assert (flat.low, flat.high) == (0.5, 0.5)


def test_sign_test_known_value() -> None:
    a = {f"c{i}": 1.0 for i in range(10)}
    b = {f"c{i}": 0.0 if i < 9 else 1.0 for i in range(10)}  # 9 positive, 1 tie
    t = s.sign_test(a, b)
    assert t.n == 9 and t.statistic == 9
    assert t.p_value == pytest.approx(2 / 512)
    b["c9"] = 2.0  # 9 positive, 1 negative
    assert s.sign_test(a, b).p_value == pytest.approx(2 * 11 / 1024)


DARWIN = [6, 8, 14, 16, 23, 24, 28, 29, 41, -48, 49, 56, 60, -67, 75]


def _pair(diffs: list[float]) -> tuple[dict[str, float], dict[str, float]]:
    return ({f"c{i}": d for i, d in enumerate(diffs)}, {f"c{i}": 0.0 for i in range(len(diffs))})


def test_wilcoxon_exact_known_values() -> None:
    t = s.wilcoxon(*_pair([1, 2, 3, 4, 5]))
    assert t.statistic == 15 and t.p_value == pytest.approx(0.0625)
    t = s.wilcoxon(*_pair([float(d) for d in DARWIN]))  # Fisher's Darwin data
    assert t.statistic == 96
    assert t.p_value == pytest.approx(0.041259765625)


def test_wilcoxon_normal_approximation() -> None:
    t = s.wilcoxon(*_pair([float(d) for d in DARWIN]), exact_max_n=0)
    # z = (|96 - 60| - 0.5) / sqrt(310)
    assert t.p_value == pytest.approx(0.04377, abs=5e-5)


def test_wilcoxon_ties_and_zeros() -> None:
    t = s.wilcoxon(*_pair([0.0, 0.5, 0.5, -0.5, 1.0]))
    assert t.n == 4  # zero dropped
    assert t.statistic == pytest.approx(2 + 2 + 4)  # mid-ranks 2,2,2,4
    assert 0 < t.p_value <= 1
    assert s.wilcoxon(*_pair([0.0, 0.0])).p_value == 1.0
    with pytest.raises(ValueError):
        s.wilcoxon({"a": 1.0}, {"b": 1.0})


def test_mcnemar_on_majority() -> None:
    a = {f"c{i}": 1.0 for i in range(14)}
    b = {f"c{i}": 0.0 for i in range(14)}
    for i in (10, 11):
        a[f"c{i}"], b[f"c{i}"] = 1 / 3, 2 / 3  # A majority-fail, B majority-success
    for i in (12, 13):
        b[f"c{i}"] = 1.0  # both succeed: concordant
    r = s.mcnemar(a, b)
    assert (r.b, r.c) == (10, 2)
    assert r.p_value == pytest.approx(158 / 4096)


def test_holm() -> None:
    adj = s.holm({"H1": 0.01, "H2a": 0.04, "H2b": 0.03})
    assert adj == pytest.approx({"H1": 0.03, "H2b": 0.06, "H2a": 0.06})
    assert s.holm({"x": 0.6, "y": 0.9}) == {"x": 1.0, "y": 1.0}


def test_cohen_kappa_known_value() -> None:
    x = [True] * 20 + [True] * 5 + [False] * 10 + [False] * 15
    y = [True] * 20 + [False] * 5 + [True] * 10 + [False] * 15
    assert s.cohen_kappa(x, y) == pytest.approx(0.4)
    assert s.cohen_kappa([True, True], [True, True]) is None
    kap = s.kappa_against(
        {"r1": True, "r2": False, "r3": True},
        {"poc_blocked": {"r1": True, "r2": False, "r3": True, "r9": False}},
    )
    assert kap == {"poc_blocked": 1.0}


def test_kappa_against_funnel_labels() -> None:
    from conftest import _record, reproduced

    from ares.eval.blue.metrics import funnel_labels

    recs = [
        _record("r1"),
        _record("r2", oracles={"poc": reproduced()}),
        _record("r3", oracles={"service_up": False}),
        _record("r4", oracles={"routes_functional": False}),
    ]
    human = {"r1": True, "r2": False, "r3": False, "r4": False}
    kap = s.kappa_against(human, funnel_labels(recs))
    assert kap["strict_fix"] == 1.0 and kap["available_fix"] == 1.0
    assert kap["poc_blocked"] == pytest.approx(s.cohen_kappa([1, 0, 1, 1], [1, 0, 0, 0]))
