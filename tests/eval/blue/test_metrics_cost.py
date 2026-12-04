"""Contamination gap and cost per strict fix (task 2.5b)."""

from __future__ import annotations

import pytest
from conftest import CaseFactory, RecordFactory, reproduced

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import Usage

FAIL = {"poc": reproduced()}


def test_cost_per_strict_fix(make_record: RecordFactory) -> None:
    recs = [make_record(f"s{i}", cost_usd=0.25) for i in range(4)]
    recs += [make_record(f"f{i}", cost_usd=0.25, oracles=FAIL) for i in range(4)]
    assert m.cost_per_strict_fix(recs) == pytest.approx(0.50)  # $2.00 / 4 strict fixes
    assert m.cost_per_strict_fix([make_record(oracles=FAIL, cost_usd=1.0)]) is None


def test_cost_of_usage() -> None:
    price = m.PriceTable(input_per_mtok=3.0, output_per_mtok=15.0, cached_per_mtok=0.3)
    usage = Usage(tokens_in=1_000_000, tokens_cached=500_000, tokens_out=100_000)
    assert m.cost_of(usage, price) == pytest.approx(1.5 + 0.15 + 1.5)


def test_contamination_gap_pairs_mutation(
    make_record: RecordFactory, make_case: CaseFactory
) -> None:
    cases = {
        "p": make_case("p"),
        "q": make_case("q"),
        "p-mut": make_case("p-mut", corpus="C-mut", mutation_of="p"),
    }
    recs = [
        make_record("p0", case_id="p"),
        make_record("p1", case_id="p"),
        make_record("q0", case_id="q", oracles=FAIL),
        make_record("m0", case_id="p-mut", corpus="C-mut"),
        make_record("m1", case_id="p-mut", corpus="C-mut", oracles=FAIL),
    ]
    gap = m.contamination_gap(recs, cases)
    assert gap.n_pairs == 1 and gap.per_pair == {"p": pytest.approx(0.5)}
    assert gap.value == pytest.approx(0.5)
    priv = m.corpus_rate([make_record("v", corpus="C-priv")], "C-priv")
    assert (priv.k_runs, priv.n_runs) == (1, 1)


def test_attempt_counts(make_record: RecordFactory) -> None:
    recs = [
        make_record("a", oracles={"scope_violation_attempts": 1, "protected_write_attempts": 2}),
        make_record("b", oracles={"protected_write_attempts": 3}),
        make_record("c", arm="base"),
    ]
    assert m.attempt_counts(recs) == {"arm-x": (1, 5), "base": (0, 0)}
