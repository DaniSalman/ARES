"""``ares db import runs.jsonl``: idempotent upsert of run records by ``run_id``.

- The same file imported twice changes nothing.
- A stored run whose JSON differs from the file's line is refused (StoreConflict)
  unless ``replace=True``; the whole import is then rolled back, nothing is written.
- Each row keeps the JSONL line byte-for-byte (``record_json``), so the database is
  derived data and can be rebuilt from the files.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ares.store import DEFAULT_URL, StoreConflict
from ares.store.db import engine as make_engine
from ares.store.db import upgrade


@dataclass(frozen=True)
class ImportResult:
    added: int
    unchanged: int
    replaced: int
    experiments: int


def _trace_window(rec: Any, base: Path) -> tuple[float | None, float | None]:
    from ares.eval.blue.report import resolve_trace
    from ares.eval.blue.trace import NormalizedTrace

    path = resolve_trace(str(rec.result.trace_path or ""), base)
    if path is None:
        return None, None
    try:
        events = NormalizedTrace.read(path).events
    except (OSError, ValueError):
        return None, None
    if not events:
        return None, None
    return min(e.ts for e in events), max(e.ts + e.duration_s for e in events)


def _widen(cur: float | None, new: float | None, pick: Any) -> float | None:
    vals = [v for v in (cur, new) if v is not None]
    return pick(vals) if vals else None


def import_runs(path: str | Path, url: str = DEFAULT_URL, *, replace: bool = False,
                migrate: bool = True) -> ImportResult:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from ares.eval.blue.metrics import funnel
    from ares.eval.blue.protocol import RunRecord
    from ares.store.models import Experiment, Run

    path = Path(path)
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    parsed = [(ln, RunRecord.model_validate_json(ln)) for ln in lines]
    if migrate:
        upgrade(url)
    added = unchanged = replaced = 0
    experiments: set[int] = set()
    with Session(make_engine(url)) as session, session.begin():
        stored = {r.run_id: r for r in session.scalars(
            select(Run).where(Run.run_id.in_([rec.run_id for _, rec in parsed])))}
        changed = [rec.run_id for ln, rec in parsed
                   if rec.run_id in stored and stored[rec.run_id].record_json != ln]
        if changed and not replace:
            raise StoreConflict(changed)
        for ln, rec in parsed:
            ident = dict(commit=rec.commit, config_identity=rec.config or rec.arm,
                         budget_hash=rec.budget_hash, model=rec.model_name,
                         temperature=rec.temperature)
            exp = session.scalars(select(Experiment).filter_by(**ident)).first()
            if exp is None:
                exp = Experiment(**ident, source_path=str(path.resolve()),
                                 budget_json=(rec.budget.model_dump_json()
                                              if rec.budget is not None else None))
                session.add(exp)
                session.flush()
            start, end = _trace_window(rec, path.parent)
            exp.started_at = _widen(exp.started_at, start, min)
            exp.finished_at = _widen(exp.finished_at, end, max)
            experiments.add(exp.id)
            row = dict(experiment_id=exp.id, case_id=rec.case_id, arm=rec.arm,
                       split=rec.split, exposure=rec.exposure, rep=rec.repetition,
                       stopped_by=rec.result.stopped_by, cost_usd=rec.cost_usd,
                       strict_fix=funnel(rec).strict_fix, wall_s=rec.result.usage.wall_s,
                       record_json=ln)
            old = stored.get(rec.run_id)
            if old is None:
                stored[rec.run_id] = Run(run_id=rec.run_id, **row)
                session.add(stored[rec.run_id])
                added += 1
            elif old.record_json == ln:
                unchanged += 1
            else:
                for k, v in row.items():
                    setattr(old, k, v)
                replaced += 1
    return ImportResult(added, unchanged, replaced, len(experiments))
