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
than silently weakening the cap. A cap must be finite and positive (QA6-2).

Every entry point resolves the ledger path first (QA6-1), so a symlinked ledger
shares one lock with its target and a settle rewrites the target, never the link.

A process killed mid-attempt (SIGKILL, power loss) leaves its line ``reserved`` at
the worst case forever: that is the fail-safe direction. Once the provider's usage
page shows what the attempt actually cost, release it with
``ares eval spend reconcile <reservation> --cost <usd>`` (:func:`reconcile`), which
rewrites only a still-``reserved`` line, under the same lock, to ``reconciled``.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import socket
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

RESERVED, SETTLED, CHARGED_ON_ERROR = "reserved", "settled", "charged_on_error"
RECONCILED = "reconciled"  # a stale reservation settled by hand (killed process)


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


def valid_cap(value: Any) -> float:
    """QA6-2: a finite, positive cap, else :class:`LedgerError` (a NaN cap would make
    every ``spent + worst > cap`` comparison False, so the cap would never stop)."""
    cap = valid_cost(value, "cap")
    if cap <= 0:
        raise LedgerError(f"cap: the spend cap must be positive, got {value!r}")
    return cap


def _resolved(path: Path) -> Path:
    """QA6-1: one canonical path for the ledger, its lock and its rewrite."""
    return Path(path).expanduser().resolve()


def read_entries(path: Path) -> list[dict[str, Any]]:
    """Every ledger line, validated (``[]`` when the file does not exist)."""
    path = _resolved(path)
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
    path = _resolved(path)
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
    if cap is not None:
        cap = valid_cap(cap)
    ledger = _resolved(ledger)
    with locked(ledger):
        spent = spend_so_far(ledger, local, out)
        if cap is not None and spent + worst > cap:
            return None
        rid = uuid.uuid4().hex
        _append(ledger, {"run_id": run_id, "attempt": attempt, "cost_usd": worst,
                         "status": RESERVED, "reservation": rid, "reserved_usd": worst,
                         "price_source": price_source, "out": out,
                         "pid": os.getpid(), "host": socket.gethostname()})
        return rid


def settle(ledger: Path, rid: str, *, cost: float | None, stopped_by: str | None) -> float:
    """Reconcile reservation ``rid``: its actual ``cost``, or (``cost=None``: the attempt
    raised) its reserved worst case. Returns the amount charged."""
    ledger = _resolved(ledger)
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


def pending(ledger: Path) -> list[dict[str, Any]]:
    """Reservations still at their worst case (an attempt in flight, or a process that
    was killed before it could settle)."""
    return [e for e in read_entries(ledger) if e.get("status") == RESERVED]


def pid_alive(pid: Any) -> bool:
    """Is ``pid`` a live process on THIS host? (signal 0: nothing is sent.) A pid that
    is not a positive int is not alive; a process owned by another user (``EPERM``)
    is alive."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reconcile(ledger: Path, rid: str, *, cost: float, note: str = "",
              force: bool = False) -> float:
    """Release a stale reservation by hand: rewrite still-``reserved`` line ``rid`` to
    ``cost`` (the attempt's actual cost, e.g. from the provider's usage page) with
    status ``reconciled``. Refuses an unknown or already reconciled/settled id, and a
    cost that is not finite and non-negative. Returns the amount now charged.

    Only for a reservation whose process is gone: reconciling an attempt that is
    still running would let it settle nothing (its settle then refuses) and undercount
    it. The reservation records the ``pid`` and ``host`` that made it, so this REFUSES
    (:class:`LedgerError`) while that pid is alive on this host, unless ``force``. A
    line from another host, or an older line with no pid, cannot be checked and is
    allowed (the operator reconciles from the provider's usage page)."""
    cost = valid_cost(cost, "reconcile")
    ledger = _resolved(ledger)
    with locked(ledger):
        entries = read_entries(ledger)
        for e in entries:
            if e.get("reservation") == rid and e.get("status") == RESERVED:
                if (not force and e.get("host") == socket.gethostname()
                        and pid_alive(e.get("pid"))):
                    raise LedgerError(
                        f"reservation {rid} belongs to pid {e['pid']}, which is still alive "
                        "on this host: reconciling a running attempt would undercount it "
                        "(wait for it, kill it, or pass --force)")
                e.update(cost_usd=cost, status=RECONCILED, stopped_by="reconciled",
                         reconcile_note=note)
                _rewrite(ledger, entries)
                return cost
    raise LedgerError(f"reservation {rid} is not pending in {ledger}")
