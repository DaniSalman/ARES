"""QA5-1/2/3: worst-case reservations under a cross-process file lock."""

from __future__ import annotations

import json
import multiprocessing as mp
from pathlib import Path

import pytest

from ares.eval.blue import spend


def _reserve(ledger: Path, cap: float | None = 1.0, worst: float = 0.4,
             run_id: str = "r") -> str | None:
    return spend.reserve(ledger, worst=worst, cap=cap, out="/o", run_id=run_id, attempt=1,
                         price_source="test")


def test_a_pending_reservation_counts_at_its_worst_case(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    a = _reserve(ledger)
    b = _reserve(ledger)
    assert a and b and _reserve(ledger) is None  # 0.4 + 0.4 + 0.4 > 1.0
    assert spend.spend_so_far(ledger) == pytest.approx(0.8)
    assert spend.settle(ledger, a, cost=0.05, stopped_by="submit") == pytest.approx(0.05)
    assert spend.spend_so_far(ledger) == pytest.approx(0.45)
    assert _reserve(ledger) is not None  # 0.45 + 0.4 <= 1.0
    entries = spend.read_entries(ledger)
    assert [e["status"] for e in entries] == ["settled", "reserved", "reserved"]
    assert len(entries) == 3  # one line per attempt


def test_an_attempt_that_raised_stays_charged_and_a_kill_stays_reserved(
        tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    a = _reserve(ledger, cap=None)
    assert a is not None
    assert spend.settle(ledger, a, cost=None, stopped_by=None) == pytest.approx(0.4)
    _reserve(ledger, cap=None)  # never settled: a process killed mid-attempt
    assert [e["status"] for e in spend.read_entries(ledger)] == ["charged_on_error",
                                                                "reserved"]
    assert spend.spend_so_far(ledger) == pytest.approx(0.8)
    with pytest.raises(spend.LedgerError, match="not pending"):
        spend.settle(ledger, a, cost=0.1, stopped_by="submit")  # already reconciled


@pytest.mark.parametrize("line", [
    '{"run_id": "x", "cost_usd": NaN}', '{"run_id": "x", "cost_usd": Infinity}',
    '{"run_id": "x", "cost_usd": -1}', '{"run_id": "x"}', '{"run_id": "x", "cost_usd": "1"}',
    '{"run_id": "x", "cost_usd": true}', '{"run_id": "x", "cost_', '[1, 2]'])
def test_invalid_ledger_lines_fail_closed(tmp_path: Path, line: str) -> None:
    ledger = tmp_path / "g.jsonl"
    ledger.write_text('{"run_id": "ok", "cost_usd": 0.1}\n' + line + "\n")
    with pytest.raises(spend.LedgerError):
        spend.spend_so_far(ledger)
    with pytest.raises(spend.LedgerError):
        _reserve(ledger)
    from ares.eval.blue.report import ledger_spend

    (tmp_path / "spend.jsonl").write_text(ledger.read_text())
    with pytest.raises(spend.LedgerError):
        ledger_spend(tmp_path)


def test_legacy_local_entries_count_once(tmp_path: Path) -> None:
    ledger, local = tmp_path / "g.jsonl", tmp_path / "out" / "spend.jsonl"
    local.parent.mkdir()
    local.write_text(json.dumps({"run_id": "s", "attempt": 1, "cost_usd": 0.002}) + "\n")
    ledger.write_text(json.dumps({"run_id": "x", "attempt": 1, "cost_usd": 0.5,
                                  "out": "/elsewhere"}) + "\n")
    assert spend.spend_so_far(ledger, local, "/o") == pytest.approx(0.502)


def _worker(ledger: str, n: int, q: mp.Queue) -> None:  # type: ignore[type-arg]
    got = [spend.reserve(Path(ledger), worst=0.4, cap=1.9, out=f"/p{n}", run_id=f"r{n}{i}",
                         attempt=1, price_source="t") for i in range(5)]
    q.put(sum(1 for g in got if g))


def test_processes_racing_on_one_ledger_never_pass_the_cap(tmp_path: Path) -> None:
    """Six real processes, five reservations each, $0.40 worst against $1.90: exactly
    four can be admitted in total, whatever the interleaving."""
    ledger = tmp_path / "g.jsonl"
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(str(ledger), n, q)) for n in range(6)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    admitted = sum(q.get(timeout=5) for _ in procs)
    assert admitted == 4
    assert spend.spend_so_far(ledger) == pytest.approx(1.6)
    assert len(spend.read_entries(ledger)) == 4
