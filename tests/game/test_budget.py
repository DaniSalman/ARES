"""R02 budget bookkeeping: reservations enforce the cap before an action."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ares.game.budget import Budget, BudgetError


def _budget() -> Budget:
    return Budget({"usd": "10.00", "tokens": 1000}, run_id="run1")


def test_reserve_reduces_available_without_committing() -> None:
    b = _budget()
    r = b.reserve("usd", "4.00", "artex task")
    assert b.reserved("usd") == Decimal("4.00")
    assert b.committed("usd") == Decimal(0)
    assert b.available("usd") == Decimal("6.00")
    assert r.reservation_id.startswith("run1-res-")


def test_reserve_over_available_is_refused() -> None:
    b = _budget()
    b.reserve("usd", "7.00", "a")
    with pytest.raises(BudgetError):
        b.reserve("usd", "4.00", "b")  # only 3.00 left


def test_two_reservations_cannot_both_take_the_last() -> None:
    b = _budget()
    b.reserve("usd", "6.00", "a")
    b.reserve("usd", "4.00", "b")  # exactly the cap
    with pytest.raises(BudgetError):
        b.reserve("usd", "0.01", "c")


def test_settle_commits_actual_and_frees_the_hold() -> None:
    b = _budget()
    r = b.reserve("usd", "4.00", "artex task")
    s = b.settle(r.reservation_id, "2.50")  # actual under the estimate
    assert s.reserved == Decimal("4.00")
    assert s.actual == Decimal("2.50")
    assert b.committed("usd") == Decimal("2.50")
    assert b.reserved("usd") == Decimal(0)
    assert b.available("usd") == Decimal("7.50")


def test_settle_over_cap_is_refused_and_reservation_stays_open() -> None:
    b = _budget()
    b.reserve("usd", "6.00", "a")
    r = b.reserve("usd", "4.00", "b")
    with pytest.raises(BudgetError):
        b.settle(r.reservation_id, "6.00")  # 6 + 6 actual = 12 > 10 cap
    assert r.reservation_id in {res.reservation_id for res in b.open_reservations}


def test_release_drops_the_hold() -> None:
    b = _budget()
    r = b.reserve("usd", "4.00", "a")
    b.release(r.reservation_id)
    assert b.available("usd") == Decimal("10.00")
    with pytest.raises(BudgetError):
        b.settle(r.reservation_id, "1.00")


def test_unknown_resource_and_reservation_raise() -> None:
    b = _budget()
    with pytest.raises(BudgetError):
        b.reserve("euros", "1", "x")
    with pytest.raises(BudgetError):
        b.release("nope")
