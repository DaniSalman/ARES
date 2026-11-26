"""QA round 6: adversarial checks of the cross-process reservation ledger (spend.py).

Real processes (spawn), SIGKILL mid-attempt and while holding the lock, concurrent
reserve+settle (rewrite vs append), double/unknown settle, invalid lines, symlinked
ledger paths, non-finite caps. Bugs are ``xfail(strict=True, reason="QA6-<n>")``.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import signal
import sys
import time
from pathlib import Path

import pytest

from ares.eval.blue import spend

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX flock/SIGKILL")


def _reserve(ledger: Path, cap: float | None = 1.0, worst: float = 0.4,
             run_id: str = "r") -> str | None:
    return spend.reserve(ledger, worst=worst, cap=cap, out="/o", run_id=run_id, attempt=1,
                         price_source="test")


# --- child-process bodies (module level for the spawn context) -------------- #


def _reserve_settle_loop(ledger: str, n: int, rounds: int) -> None:
    p = Path(ledger)
    for i in range(rounds):
        rid = spend.reserve(p, worst=0.4, cap=None, out=f"/o{n}", run_id=f"p{n}-{i}",
                            attempt=1, price_source="test")
        assert rid is not None
        spend.settle(p, rid, cost=0.01, stopped_by="submit")


def _reserve_then_die(ledger: str) -> None:
    spend.reserve(Path(ledger), worst=0.4, cap=None, out="/o", run_id="killed", attempt=1,
                  price_source="test")
    os.kill(os.getpid(), signal.SIGKILL)  # killed mid-attempt: no settle, no finally


def _die_holding_the_lock(ledger: str) -> None:
    with spend.locked(Path(ledger)):
        os.kill(os.getpid(), signal.SIGKILL)


def _run(target: object, *args: object) -> int | None:
    ctx = mp.get_context("spawn")
    p = ctx.Process(target=target, args=args)  # type: ignore[arg-type]
    p.start()
    p.join(60)
    return p.exitcode


# --- tests ------------------------------------------------------------------- #


def test_concurrent_reserve_and_settle_lose_no_line(tmp_path: Path) -> None:
    """settle() rewrites the file (os.replace) while others append: under the lock no
    append may be lost and every reservation ends settled."""
    ledger = tmp_path / "g.jsonl"
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=_reserve_settle_loop, args=(str(ledger), n, 15))
             for n in range(5)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(120)
    assert [p.exitcode for p in procs] == [0] * 5
    entries = spend.read_entries(ledger)
    assert len(entries) == 75
    assert {e["status"] for e in entries} == {spend.SETTLED}
    assert spend.spend_so_far(ledger) == pytest.approx(0.75)


def test_a_sigkilled_attempt_stays_reserved_at_its_worst_case(tmp_path: Path) -> None:
    """Documented behaviour: a reservation of a killed process is never freed."""
    ledger = tmp_path / "g.jsonl"
    assert _run(_reserve_then_die, str(ledger)) == -signal.SIGKILL
    entries = spend.read_entries(ledger)
    assert [(e["run_id"], e["status"]) for e in entries] == [("killed", spend.RESERVED)]
    assert spend.spend_so_far(ledger) == pytest.approx(0.4)
    assert _reserve(ledger, cap=0.7) is None  # 0.4 (stale) + 0.4 > 0.7: still charged
    assert _reserve(ledger, cap=0.8) is not None


def test_a_process_killed_holding_the_lock_does_not_deadlock_others(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    assert _run(_die_holding_the_lock, str(ledger)) == -signal.SIGKILL
    t0 = time.monotonic()
    assert _reserve(ledger) is not None  # flock died with its holder
    assert time.monotonic() - t0 < 5


def test_settling_twice_or_an_unknown_reservation_refuses(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    assert rid is not None
    spend.settle(ledger, rid, cost=0.1, stopped_by="submit")
    with pytest.raises(spend.LedgerError):
        spend.settle(ledger, rid, cost=0.0, stopped_by="submit")  # would undercharge
    with pytest.raises(spend.LedgerError):
        spend.settle(ledger, "nope", cost=0.0, stopped_by=None)
    assert spend.spend_so_far(ledger) == pytest.approx(0.1)


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), -0.01])
def test_settle_refuses_an_invalid_actual_cost(tmp_path: Path, cost: float) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    assert rid is not None
    with pytest.raises(spend.LedgerError):
        spend.settle(ledger, rid, cost=cost, stopped_by="submit")
    assert spend.read_entries(ledger)[0]["status"] == spend.RESERVED  # still charged


@pytest.mark.parametrize("line", [
    '{"cost_usd": true}', '{"cost_usd": "0.1"}', '{"cost_usd": Infinity}',
    '{"cost_usd": -Infinity}', '{"cost_usd": null}', '[0.1]', '0.5', '{"cost_usd": 1e999}',
])
def test_more_invalid_lines_fail_closed(tmp_path: Path, line: str) -> None:
    ledger = tmp_path / "g.jsonl"
    ledger.write_text('{"cost_usd": 0.1}\n' + line + "\n")
    with pytest.raises(spend.LedgerError):
        _reserve(ledger)


@pytest.mark.parametrize("worst", [float("nan"), float("inf"), -1.0])
def test_reserve_refuses_an_invalid_worst_case(tmp_path: Path, worst: float) -> None:
    with pytest.raises(spend.LedgerError):
        _reserve(tmp_path / "g.jsonl", worst=worst)


@pytest.mark.xfail(strict=True, reason="QA6-2: a NaN cap is accepted (CLI/env and "
                   "reserve); every 'spent + worst > cap' is False, the cap never stops")
def test_a_nan_cap_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.cli import _max_spend

    monkeypatch.setenv("ARES_MAX_SPEND_USD", "nan")
    with pytest.raises(ValueError):
        _max_spend(None)


@pytest.mark.xfail(strict=True, reason="QA6-2: reserve() does not validate the cap")
def test_reserve_with_a_nan_cap_admits_nothing_unbounded(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    admitted = sum(1 for _ in range(10) if _reserve(ledger, cap=float("nan")) is not None)
    assert admitted == 0


@pytest.mark.xfail(strict=True, reason="QA6-1: lock and rewrite use the unresolved path; "
                   "a symlinked ledger gets its own lock file and settle() replaces the "
                   "symlink with a regular file, splitting the ledger in two")
def test_a_symlinked_ledger_path_shares_one_ledger_and_lock(tmp_path: Path) -> None:
    real = tmp_path / "real" / "spend.jsonl"
    real.parent.mkdir()
    link = tmp_path / "spend.jsonl"
    real.touch()
    link.symlink_to(real)
    rid = _reserve(link, cap=None)
    assert rid is not None
    spend.settle(link, rid, cost=0.1, stopped_by="submit")
    assert link.is_symlink()  # fails: os.replace swapped the link for a file
    assert spend.spend_so_far(real) == pytest.approx(0.1)


def test_reservations_are_visible_through_the_out_dir_local_ledger_merge(
        tmp_path: Path) -> None:
    """A pending global reservation and the local ledger's legacy lines both count;
    the local CHARGED/SETTLED copy of a global attempt is not counted twice."""
    ledger = tmp_path / "g.jsonl"
    local = tmp_path / "out" / "spend.jsonl"
    local.parent.mkdir()
    rid = spend.reserve(ledger, worst=0.4, cap=None, out="/o", run_id="r1", attempt=1,
                        price_source="t", local=local)
    assert rid is not None
    spend.settle(ledger, rid, cost=0.1, stopped_by="submit")
    local.write_text('{"run_id": "r1", "attempt": 1, "cost_usd": 0.1}\n'
                     '{"run_id": "old", "attempt": 1, "cost_usd": 0.2}\n')
    assert spend.spend_so_far(ledger, local, "/o") == pytest.approx(0.3)
