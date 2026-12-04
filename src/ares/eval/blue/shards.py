"""Parallel evaluation by process shards (``ares eval blue --jobs N``).

Why shards and not threads. One ``run_eval`` owns a single oracle container
(:meth:`OracleExecutor.prepare` tears down the previous one: "a fresh oracle container for every
attempt", N9), a single capturing-sandbox list, a single ``CurrentTask`` and a single run-stats
recorder. Running two attempts in one process would make them clobber each other, and the oracle
verdict of one run could be read from the container of another. So ``--jobs N`` runs N
``run_eval`` PROCESSES, each with its own ``--out`` directory, work root, oracle container and
sandboxes (container names are uuid-based), and each owning the cells ``index % N == K`` of the
(case, exposure, repetition) enumeration (every arm of a cell stays in one shard, so an arm
comparison is never split and the v2 rotation, keyed on the global cell index, is unchanged).

What is shared is the spend ledger: :mod:`ares.eval.blue.spend` already serialises every
reservation under an exclusive ``flock`` on a sidecar lock file, re-reads the ledger inside the
lock and admits an attempt only if ``settled + the worst case of every outstanding reservation +
this attempt's worst case <= cap``. That is the cross-process (and cross-thread: each call opens
its own descriptor) guarantee the shards rely on; the shards need no other coordination.

After the shards finish, :func:`merge_shards` combines their outputs into the parent ``--out``:
``runs.jsonl`` (a run id in two shards is refused), the run-stats sidecar, ``excluded.json``
(union) and the traces; the summary is then recomputed from the merged ``runs.jsonl`` by the
ordinary offline ``--recompute`` path. The shard directories stay where they are.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

MAX_JOBS = 4  # the largest N the CLI accepts (see the labs/blue docs for the safe N)
SHARDS_DIR = "shards"
RUNSTATS = "v2_runstats.jsonl"
RUNS = "runs.jsonl"
EXCLUDED = "excluded.json"
TRACES = "traces"
JOBS_FILE = "jobs.json"


class ShardError(ValueError):
    """A shard specification or a shard merge that cannot be accepted."""


def parse_shard(spec: str) -> tuple[int, int]:
    """``"K/N"`` -> ``(K, N)`` with ``0 <= K < N <= MAX_JOBS``."""
    left, sep, right = spec.partition("/")
    if not sep or not left.strip().isdigit() or not right.strip().isdigit():
        raise ShardError(f"--shard must look like K/N (for example 0/2), got {spec!r}")
    k, n = int(left), int(right)
    if not 1 <= n <= MAX_JOBS or not 0 <= k < n:
        raise ShardError(f"--shard K/N needs 1 <= N <= {MAX_JOBS} and 0 <= K < N, got {spec!r}")
    return k, n


def in_shard(cell: int, shard: tuple[int, int] | None) -> bool:
    """Does this shard own the cell with global index ``cell``? (``None``: everything.)"""
    return shard is None or cell % shard[1] == shard[0]


def validate_shard(shard: tuple[int, int] | None) -> None:
    if shard is not None:
        k, n = shard
        if not 1 <= n <= MAX_JOBS or not 0 <= k < n:
            raise ShardError(f"shard {k}/{n} is not valid (1 <= N <= {MAX_JOBS}, 0 <= K < N)")


def shard_dir(out: Path, k: int, n: int) -> Path:
    return out / SHARDS_DIR / f"shard-{k}of{n}"


def shard_dirs(out: Path, n: int) -> list[Path]:
    return [shard_dir(out, k, n) for k in range(n)]


def layout_problems(out: Path, n: int) -> list[str]:
    """Why ``--jobs n`` may not use ``out``: a sequential run already lives there, or shards of
    another N do (resuming needs the same N, so no cell is run twice or lost)."""
    problems: list[str] = []
    shards = out / SHARDS_DIR
    if (out / RUNS).is_file() and not shards.is_dir():
        problems.append(f"{out / RUNS} is the output of a sequential run: use a fresh --out "
                        "directory for --jobs (or run without --jobs to resume it)")
    if shards.is_dir():
        other = sorted(p.name for p in shards.iterdir()
                       if p.is_dir() and p.name.startswith("shard-")
                       and not p.name.endswith(f"of{n}"))
        if other:
            problems.append(f"{shards} already holds shards of another --jobs ({', '.join(other)}):"
                            " resume with the same N, or use a fresh --out directory")
    return problems


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _lines(path: Path) -> list[str]:
    return [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()] \
        if path.is_file() else []


def merge_shards(out: Path, dirs: Sequence[Path]) -> Path:
    """Merge the shard outputs ``dirs`` into ``out`` and return the merged ``runs.jsonl``.

    - ``runs.jsonl``: every run record, in shard order; a ``run_id`` that two shards both hold is
      refused (a cell belongs to one shard, so that means a corrupt or mixed ``--out``);
    - ``v2_runstats.jsonl``: the rows, in shard order (written only when a shard has one);
    - ``excluded.json``: the union of the shards' exclusions, per case;
    - ``traces/``: every trace file, copied; a name present with different bytes is refused.

    The spend ledgers are NOT merged: the cap and the report's spend come from the one shared
    ledger, and a per-shard ``spend.jsonl`` copied here would be counted twice."""
    seen: dict[str, str] = {}
    runs: list[str] = []
    for d in dirs:
        for ln in _lines(d / RUNS):
            try:
                run_id = str(json.loads(ln)["run_id"])
            except (ValueError, KeyError, TypeError) as exc:
                raise ShardError(f"{d / RUNS}: a line is not a run record ({exc})") from exc
            if run_id in seen:
                raise ShardError(f"run {run_id} is in both {seen[run_id]} and {d.name}: the "
                                 "shards overlap; refusing to merge")
            seen[run_id] = d.name
            runs.append(ln)
    stats = [ln for d in dirs for ln in _lines(d / RUNSTATS)]
    excluded: dict[str, list[str]] = {}
    for d in dirs:
        side = d / EXCLUDED
        if side.is_file():
            for case, why in json.loads(side.read_text(encoding="utf-8")).items():
                merged = excluded.setdefault(case, [])
                merged.extend(w for w in why if w not in merged)
    for d in dirs:
        src = d / TRACES
        if not src.is_dir():
            continue
        dest_dir = out / TRACES
        dest_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(src.iterdir()):
            if not f.is_file():
                continue
            dest = dest_dir / f.name
            if dest.exists() and dest.read_bytes() != f.read_bytes():
                raise ShardError(f"trace {f.name} exists in {dest_dir} with other content; "
                                 "refusing to overwrite it")
            if not dest.exists():
                shutil.copy2(f, dest)
    out.mkdir(parents=True, exist_ok=True)
    merged_runs = out / RUNS
    _atomic_write(merged_runs, ("\n".join(runs) + "\n" if runs else "").encode("utf-8"))
    if stats:
        _atomic_write(out / RUNSTATS, ("\n".join(stats) + "\n").encode("utf-8"))
    _atomic_write(out / EXCLUDED, (json.dumps(
        {k: v for k, v in sorted(excluded.items())}, indent=2) + "\n").encode("utf-8"))
    return merged_runs


__all__ = ["JOBS_FILE", "MAX_JOBS", "SHARDS_DIR", "ShardError", "in_shard", "layout_problems",
           "merge_shards", "parse_shard", "shard_dir", "shard_dirs", "validate_shard"]
