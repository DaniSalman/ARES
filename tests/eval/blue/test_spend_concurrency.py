"""Concurrent admission at the spend cap (``--jobs``): the rule is
``settled + every outstanding reservation + this attempt's worst case <= cap``, checked under the
ledger's file lock, so any interleaving of threads and processes admits exactly what fits.

Real threads and real (``spawn``) processes on a real ledger file; no model, no container."""

from __future__ import annotations

import json
import multiprocessing as mp
import random
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_spend_ledger import FakeExecutor, Spender  # noqa: E402

from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue import spend  # noqa: E402
from ares.eval.blue.protocol import Budget  # noqa: E402
from ares.eval.blue.run import RunConfig, run_eval  # noqa: E402
from ares.eval.blue.sandbox import EgressSelfTest  # noqa: E402

EPS = 1e-9


def _reserve(ledger: Path, *, worst: float, cap: float | None, who: str = "w",
             n: int = 0) -> str | None:
    return spend.reserve(ledger, worst=worst, cap=cap, out=f"/o/{who}", run_id=f"{who}-{n}",
                         attempt=1, price_source="t")


def _total(ledger: Path) -> float:
    return spend.total(spend.read_entries(ledger))


def test_the_boundary_is_inclusive_and_one_cent_over_is_refused(tmp_path: Path) -> None:
    ledger = tmp_path / "l.jsonl"
    ids = [_reserve(ledger, worst=0.25, cap=1.0, n=i) for i in range(4)]
    assert all(ids) and _total(ledger) == pytest.approx(1.0)  # spent + worst == cap: admitted
    assert _reserve(ledger, worst=0.01, cap=1.0, n=9) is None  # nothing fits any more
    assert _reserve(ledger, worst=0.25, cap=1.0, n=10) is None
    assert len(spend.read_entries(ledger)) == 4  # a refusal writes nothing


def test_a_settle_frees_exactly_the_difference_and_outstanding_ones_keep_counting(
        tmp_path: Path) -> None:
    ledger = tmp_path / "l.jsonl"
    a, b, c = (_reserve(ledger, worst=0.25, cap=1.0, n=i) for i in range(3))
    assert a and b and c  # 0.75 outstanding
    assert _reserve(ledger, worst=0.30, cap=1.0, n=3) is None  # 0.75 + 0.30 > 1.0
    spend.settle(ledger, a, cost=0.05, stopped_by="submit")  # 0.05 + 0.50 outstanding
    assert _reserve(ledger, worst=0.30, cap=1.0, n=4) is not None  # 0.55 + 0.30 = 0.85
    assert _reserve(ledger, worst=0.30, cap=1.0, n=5) is None  # 0.85 + 0.30 > 1.0
    assert _total(ledger) == pytest.approx(0.85)
    assert [e["status"] for e in spend.read_entries(ledger)].count("reserved") == 3


@pytest.mark.parametrize("worst", [0.25, 0.3, 0.07])
def test_threads_released_together_admit_exactly_what_fits(tmp_path: Path, worst: float) -> None:
    ledger = tmp_path / "l.jsonl"
    cap, n_threads, tries = 1.0, 16, 6
    barrier = threading.Barrier(n_threads)
    admitted: list[int] = []
    lock = threading.Lock()

    def work(i: int) -> None:
        barrier.wait()
        got = sum(1 for t in range(tries)
                  if _reserve(ledger, worst=worst, cap=cap, who=f"t{i}", n=t) is not None)
        with lock:
            admitted.append(got)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    fits = int((cap + EPS) // worst)
    assert sum(admitted) == fits  # none refused that fits, none admitted that does not
    assert _total(ledger) <= cap + EPS
    assert len(spend.read_entries(ledger)) == fits and len(
        {e["reservation"] for e in spend.read_entries(ledger)}) == fits


def test_the_total_never_exceeds_the_cap_while_threads_reserve_and_settle(
        tmp_path: Path) -> None:
    """Workers reserve, hold, then settle at a fraction of the worst case, over and over; a
    monitor reads the ledger under its lock all along. At no instant do settled plus outstanding
    exceed the cap, and what was freed by a settle is admitted again."""
    ledger = tmp_path / "l.jsonl"
    cap, worst = 1.0, 0.3
    stop = threading.Event()
    peaks: list[float] = []
    rng = random.Random(7)  # noqa: S311 - a test schedule, not a secret
    holds = [rng.uniform(0.0, 0.004) for _ in range(400)]
    counts = {"admitted": 0, "refused": 0}
    lock = threading.Lock()

    def monitor() -> None:
        while not stop.is_set():
            with spend.locked(ledger):
                peaks.append(_total(ledger) if ledger.exists() else 0.0)

    def work(i: int) -> None:
        for t in range(25):
            rid = _reserve(ledger, worst=worst, cap=cap, who=f"t{i}", n=t)
            if rid is None:
                with lock:
                    counts["refused"] += 1
                continue
            time.sleep(holds[(i * 25 + t) % len(holds)])
            spend.settle(ledger, rid, cost=0.02, stopped_by="submit")
            with lock:
                counts["admitted"] += 1

    mon = threading.Thread(target=monitor)
    mon.start()
    workers = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    stop.set()
    mon.join()
    assert peaks and max(peaks) <= cap + EPS
    assert counts["admitted"] > 3  # settles freed room again and again (3 fit at once)
    entries = spend.read_entries(ledger)
    assert all(e["status"] == "settled" for e in entries)
    assert len(entries) == counts["admitted"]
    assert _total(ledger) == pytest.approx(0.02 * counts["admitted"])


def _proc(ledger: str, who: int, settle_cost: float | None, q: Any) -> None:
    got = 0
    for t in range(8):
        rid = spend.reserve(Path(ledger), worst=0.3, cap=1.0, out=f"/p{who}",
                            run_id=f"p{who}-{t}", attempt=1, price_source="t")
        if rid is None:
            continue
        got += 1
        if settle_cost is not None:
            spend.settle(Path(ledger), rid, cost=settle_cost, stopped_by="submit")
    q.put(got)


def test_processes_admit_exactly_what_fits_and_outstanding_reservations_block_the_rest(
        tmp_path: Path) -> None:
    """Six real processes, eight reservations each, never settled: $0.30 against $1.00 admits
    exactly three, whatever the interleaving; the other 45 are refused with nothing written."""
    ledger = tmp_path / "l.jsonl"
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_proc, args=(str(ledger), i, None, q)) for i in range(6)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    assert sum(q.get(timeout=5) for _ in procs) == 3
    assert [e["status"] for e in spend.read_entries(ledger)] == ["reserved"] * 3
    assert _total(ledger) == pytest.approx(0.9)


def test_processes_that_settle_cheaply_keep_the_total_under_the_cap(tmp_path: Path) -> None:
    ledger = tmp_path / "l.jsonl"
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_proc, args=(str(ledger), i, 0.1, q)) for i in range(4)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    admitted = sum(q.get(timeout=5) for _ in procs)
    entries = spend.read_entries(ledger)
    assert len(entries) == admitted and admitted >= 3
    assert all(e["status"] == "settled" for e in entries)
    assert _total(ledger) == pytest.approx(0.1 * admitted) and _total(ledger) <= 1.0 + EPS


def test_two_run_loops_sharing_a_ledger_never_spend_past_the_cap(
        tmp_path: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two ``run_eval`` loops (the shards of ``--jobs 2``), each with its own out directory and
    work root, race on one ledger: $0.40 worst case, $0.20 actual, cap $1.00. Every admission
    held settled + outstanding + worst <= cap at the moment it was made; together they ran at
    most what the cap allows, and both report the stop."""
    prices = tmp_path / "prices.yaml"
    prices.write_text("models:\n  fake/priced:\n    input_per_mtok: 1.0\n"
                      "    cached_per_mtok: 0.1\n    output_per_mtok: 4.0\n"
                      "    retrieved: '2026-11-24'\n")
    ledger, cap = tmp_path / "ledger" / "spend.jsonl", 1.0
    arm = Spender()
    arm_lock = threading.Lock()
    real_remediate = arm.remediate

    def slow(task: Any) -> Any:
        time.sleep(0.02)  # attempts overlap, so their reservations are outstanding together
        with arm_lock:
            return real_remediate(task)

    arm.remediate = slow  # type: ignore[method-assign]
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arm)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))
    seen: list[float] = []
    real_reserve = spend.reserve

    def checked(*a: Any, **kw: Any) -> str | None:
        rid = real_reserve(*a, **kw)
        if rid is not None:
            with spend.locked(ledger):
                seen.append(_total(ledger))
        return rid

    monkeypatch.setattr(spend, "reserve", checked)
    cases = [make_case(f"c{i}") for i in range(6)]

    def shard(k: int) -> None:
        cfg = RunConfig(arms=("ares-blue-stub",), budget=Budget(
            max_tokens=100_000, max_tool_calls=10, max_wall_s=60), commit="c", repetitions=1,
            model_name="fake/priced", max_spend_usd=cap, prices_file=prices, spend_ledger=ledger,
            shard=(k, 2))
        work = tmp_path / f"work{k}"
        work.mkdir()
        run_eval(cases, cfg, executor=FakeExecutor(work),  # type: ignore[arg-type]
                 egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / f"out{k}")

    threads = [threading.Thread(target=shard, args=(k,)) for k in (0, 1)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen and max(seen) <= cap + EPS  # every admission left the total within the cap
    entries = spend.read_entries(ledger)
    assert all(e["status"] == "settled" for e in entries)
    assert _total(ledger) <= cap + EPS and arm.n == len(entries)
    assert 2 <= arm.n <= 4  # at most 0.6 settled + 0.4 worst fits: the cap stopped the rest
    outs = {Path(e["out"]).name for e in entries}
    assert outs <= {"out0", "out1"} and len(outs) == 2  # each shard has its own out directory
    stops = [json.loads((tmp_path / f"out{k}" / "summary.json").read_text())["stopped"]
             for k in (0, 1)]
    assert any(st and "spend cap" in st for st in stops)  # 6 cells of 0.2 do not fit in 1.0
