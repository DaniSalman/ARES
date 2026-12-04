"""QA8-4: ``ares eval spend reconcile`` refuses while the reserving pid is alive on this
host (reconciling a running attempt would undercount it), unless ``--force``."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from ares.cli import main
from ares.eval.blue import spend


def _reserve(ledger: Path, run_id: str = "r") -> str:
    rid = spend.reserve(ledger, worst=0.4, cap=None, out="/o", run_id=run_id, attempt=1,
                        price_source="t")
    assert rid is not None
    return rid


def _edit(ledger: Path, rid: str, **fields: object) -> None:
    entries = spend.read_entries(ledger)
    for e in entries:
        if e["reservation"] == rid:
            e.update(fields)
    spend._rewrite(ledger, entries)


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _cli(ledger: Path, *args: str) -> int:
    return main(["eval", "spend", "--spend-ledger", str(ledger), *args])


def test_reserve_records_the_pid_and_host(tmp_path: Path) -> None:
    import os

    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    (entry,) = spend.read_entries(ledger)
    assert entry["reservation"] == rid
    assert entry["pid"] == os.getpid() and entry["host"] == socket.gethostname()


def test_an_alive_pid_is_refused_and_the_line_is_left_alone(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)  # this very process: alive
    assert _cli(ledger, "reconcile", rid, "--cost", "0.01") == 2
    err = capsys.readouterr().err
    assert "still alive" in err and "--force" in err
    (entry,) = spend.read_entries(ledger)
    assert entry["status"] == spend.RESERVED and entry["cost_usd"] == 0.4
    with pytest.raises(spend.LedgerError, match="still alive"):
        spend.reconcile(ledger, rid, cost=0.01)


def test_force_overrides_an_alive_pid(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    assert _cli(ledger, "reconcile", rid, "--cost", "0.01", "--force") == 0
    (entry,) = spend.read_entries(ledger)
    assert entry["status"] == spend.RECONCILED and entry["cost_usd"] == 0.01


def test_a_dead_pid_reconciles_without_force(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    _edit(ledger, rid, pid=_dead_pid())
    assert _cli(ledger, "reconcile", rid, "--cost", "0.02") == 0
    assert spend.spend_so_far(ledger) == pytest.approx(0.02)


@pytest.mark.parametrize("fields", [
    {"host": "some-other-machine"},   # its pid means nothing here
    {"pid": None, "host": None},      # an older line with no pid (before QA8-4)
    {"pid": "123", "host": None},
])
def test_a_line_whose_pid_cannot_be_checked_is_not_blocked(
        tmp_path: Path, fields: dict[str, object]) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)  # pid = this live process, then edited to be unverifiable
    _edit(ledger, rid, **fields)
    assert _cli(ledger, "reconcile", rid, "--cost", "0.02") == 0


def test_unknown_id_is_refused_even_with_force(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    _reserve(ledger)
    assert _cli(ledger, "reconcile", "deadbeef", "--cost", "0", "--force") == 2
    assert _cli(ledger, "reconcile", "deadbeef", "--cost", "0") == 2


def test_reconcile_twice_is_refused_even_with_force(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    _edit(ledger, rid, pid=_dead_pid())
    assert _cli(ledger, "reconcile", rid, "--cost", "0.02") == 0
    assert _cli(ledger, "reconcile", rid, "--cost", "0") == 2
    assert _cli(ledger, "reconcile", rid, "--cost", "0", "--force") == 2
    assert spend.spend_so_far(ledger) == pytest.approx(0.02)


def test_pending_lists_the_pid_and_host(tmp_path: Path,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "g.jsonl"
    _reserve(ledger)
    assert _cli(ledger, "pending") == 0
    (row,) = json.loads(capsys.readouterr().out)["pending"]
    assert row["host"] == socket.gethostname() and isinstance(row["pid"], int)


@pytest.mark.parametrize("pid", [None, True, 0, -1, "1", 1.5])
def test_pid_alive_rejects_non_pids(pid: object) -> None:
    assert spend.pid_alive(pid) is False
