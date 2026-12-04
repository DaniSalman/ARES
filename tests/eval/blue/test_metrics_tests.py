"""Regression-test validity (task 2.2; spec "Regression-test validity by revert")."""

from __future__ import annotations

import pytest
from conftest import RecordFactory

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import EmittedTestOutcome, TestStatus

P: TestStatus = "pass"
A: TestStatus = "fail_assert"
E: TestStatus = "fail_error"


def _t(
    patched: TestStatus, reverted: TestStatus, reference: TestStatus, name: str = "t"
) -> EmittedTestOutcome:
    return EmittedTestOutcome(
        name=name, patched=(patched,) * 3, reverted=(reverted,) * 3, reference=(reference,) * 3
    )


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (_t(P, A, P), "discriminating"),
        (_t(P, A, A), "implementation-coupled"),
        (_t(P, E, P), "error-on-revert"),
        (_t(P, P, P), "vacuous"),
        (_t(A, A, P), "broken"),
        (_t(E, P, P), "broken"),
    ],
)
def test_classes(outcome: EmittedTestOutcome, expected: str) -> None:
    assert m.classify_test(outcome) == expected


def test_flaky_in_any_place() -> None:
    t = EmittedTestOutcome(name="t", patched=(P, P, P), reverted=(A, P, A), reference=(P, P, P))
    assert m.classify_test(t) == "flaky"
    t = EmittedTestOutcome(name="t", patched=(P, A, P), reverted=(A,) * 3, reference=(P,) * 3)
    assert m.classify_test(t) == "flaky"


def test_validity_and_emission(make_record: RecordFactory) -> None:
    tests = (_t(P, A, P, "a"), _t(P, P, P, "b"), _t(P, E, P, "c"), _t(P, A, P, "d"))
    rec = make_record("r1", oracles={"emitted_tests": tests}, result={"emitted_tests": ("t.py",)})
    assert m.test_validity(rec) == 0.5
    assert m.strict_with_nondiscriminating_test(rec)
    none = make_record("r2")
    assert m.test_validity(none) is None  # n/a, never 0 or 1
    assert not m.strict_with_nondiscriminating_test(none)
    em = m.test_emission_rate([rec, none])
    assert (em.k_runs, em.n_runs) == (1, 2)
