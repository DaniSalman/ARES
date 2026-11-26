"""The spend ledger: cross-process reservations under a file lock (QA5-1/2/3).

One JSONL line per model attempt. Before an attempt, :func:`reserve` takes an
exclusive ``flock`` on ``<ledger>.lock``, re-reads the ledger, checks that the spend
so far plus the attempt's worst case stays within the cap, and appends a
``reserved`` line charged at that worst case. After the attempt, :func:`settle`
rewrites that line (atomically, under the same lock) to its actual cost
(``settled``), or keeps the worst case when the attempt raised
(``charged_on_error``). A reservation counts at its worst case until it is
reconciled, so concurrent invocations sharing one ledger can never jointly pass
the cap, and an attempt that raises, or a process that is killed, stays charged.

Every line is validated when read: a line that is not JSON, or a cost that is
missing, non-finite or negative, raises :class:`LedgerError` (fail closed) rather
than silently weakening the cap.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

RESERVED, SETTLED, CHARGED_ON_ERROR = "reserved", "settled", "charged_on_error"


class LedgerError(ValueError):
    """The ledger cannot be trusted (unparsable line or invalid cost): fail closed."""


def valid_cost(value: Any, where: str) -> float:
    """A finite, non-negative cost, else :class:`LedgerError`."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise LedgerError(f"{where}: cost_usd is missing or not a number ({value!r})")
    cost = float(value)
    if not math.isfinite(cost) or cost < 0:
        raise LedgerError(f"{where}: cost_usd {value!r} is not a finite, non-negative "
                          "amount; refusing to compute spend from it")
    return cost


def read_entries(path: Path) -> list[dict[str, Any]]:
    """Every ledger line, validated (``[]`` when the file does not exist)."""
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not ln.strip():
            continue
        try:
            entry = json.loads(ln)
        except ValueError as exc:  # a torn line (crash mid-append) never resets spend
            raise LedgerError(f"{path}:{i}: unparsable ledger line ({exc})") from exc
        if not isinstance(entry, dict):
            raise LedgerError(f"{path}:{i}: a ledger line must be a JSON object")
        valid_cost(entry.get("cost_usd"), f"{path}:{i}")
        out.append(entry)
    return out


def total(entries: list[dict[str, Any]]) -> float:
    """Spend of validated entries; a reservation counts at its reserved worst case."""
    return sum(float(e["cost_usd"]) for e in entries)


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """An exclusive lock for ``path``'s ledger, held on a sidecar ``.lock`` file (the
    ledger itself is replaced on settle, so it cannot carry the lock)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _append(path: Path, entry: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, allow_nan=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _rewrite(path: Path, entries: list[dict[str, Any]]) -> None:
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for e in entries:
                fh.write(json.dumps(e, allow_nan=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def legacy_local(entries: list[dict[str, Any]], local: Path | None,
                 out: str) -> list[dict[str, Any]]:
    """Entries of an ``--out`` directory's own ledger that the global one lacks (a
    directory written before the global ledger existed, e.g. the 2026-11-24 smoke)."""
    if local is None:
        return []
    known = {(e.get("out"), e.get("run_id"), e.get("attempt")) for e in entries}
    return [e for e in read_entries(local)
            if (out, e.get("run_id"), e.get("attempt")) not in known]


def spend_so_far(ledger: Path, local: Path | None = None, out: str = "") -> float:
    """Validated spend: the ledger (reservations at their worst case) plus legacy
    local entries the ledger lacks."""
    entries = read_entries(ledger)
    return total(entries) + total(legacy_local(entries, local, out))


def reserve(ledger: Path, *, worst: float, cap: float | None, out: str, run_id: str,
            attempt: int, price_source: str, local: Path | None = None) -> str | None:
    """Reserve ``worst`` for one attempt; ``None`` (nothing written) if the cap forbids it.

    Under the lock: re-read, check ``spent + worst <= cap``, append a ``reserved`` line."""
    worst = valid_cost(worst, "reservation")
    with locked(ledger):
        spent = spend_so_far(ledger, local, out)
        if cap is not None and spent + worst > cap:
            return None
        rid = uuid.uuid4().hex
        _append(ledger, {"run_id": run_id, "attempt": attempt, "cost_usd": worst,
                         "status": RESERVED, "reservation": rid, "reserved_usd": worst,
                         "price_source": price_source, "out": out})
        return rid


def settle(ledger: Path, rid: str, *, cost: float | None, stopped_by: str | None) -> float:
    """Reconcile reservation ``rid``: its actual ``cost``, or (``cost=None``: the attempt
    raised) its reserved worst case. Returns the amount charged."""
    with locked(ledger):
        entries = read_entries(ledger)
        for e in entries:
            if e.get("reservation") == rid and e.get("status") == RESERVED:
                if cost is None:
                    e.update(status=CHARGED_ON_ERROR, stopped_by="exception")
                else:
                    e.update(cost_usd=valid_cost(cost, "settle"), status=SETTLED,
                             stopped_by=stopped_by)
                _rewrite(ledger, entries)
                return float(e["cost_usd"])
    raise LedgerError(f"reservation {rid} is not pending in {ledger}")
